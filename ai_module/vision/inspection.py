from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
import json
import re
import uuid
import time
import threading
import queue
from types import SimpleNamespace
import cv2
import numpy as np

from .alignment import align_feature_based
from .api_client import APIClient, InspectionPayload
from .binarization import binarize, largest_contour_mask
from .config import Config
from .camera import CameraManager
from .model_registry import ModelRegistry
from .roi import crop_roi
from .storage import ensure_dir, imread_unicode, imwrite_unicode

try:
    from utils.logger import logger
except Exception:
    logger = None
from .capillary_metrics import (
    area_diff_ratio as metric_area_diff_ratio,
    best_normalized_match as metric_best_normalized_match,
    binary_iou as metric_binary_iou,
    build_fast_features as metric_build_fast_features,
    build_model_measurement_stats as metric_build_model_measurement_stats,
    capillary_mask as metric_capillary_mask,
    extract_main_object as metric_extract_main_object,
    hu_distance as metric_hu_distance,
    normalize_mask_canvas as metric_normalize_mask_canvas,
    normalized_variants as metric_normalized_variants,
    opening_gap_metrics as metric_opening_gap_metrics,
    raw_mask_metrics as metric_raw_mask_metrics,
    relative_diff as metric_relative_diff,
    rotate_to_canonical as metric_rotate_to_canonical,
    skeleton_metrics as metric_skeleton_metrics,
    skeletonize_mask as metric_skeletonize_mask,
    wire_length_metrics as metric_wire_length_metrics,
)


@dataclass
class InspectionResult:
    approved: bool
    model_name: str
    best_reference: str | None
    score_iou: float
    area_diff_ratio: float
    hu_distance: float
    match_count: int
    inlier_ratio: float
    reasons: list[str]
    elapsed_ms: float
    evidence_path: str | None
    item_id: str | None = None
    external_item_id: str | None = None
    geometry_veto: str = ""

    def to_dict(self):
        return asdict(self)


def crosses_coil_center(image, silhouette):
    """Detecta um trecho claro e retilíneo atravessando o miolo escuro do 2517."""
    x, y, w, h = cv2.boundingRect(silhouette)
    if min(w, h) < 24:
        return False
    mask = cv2.copyMakeBorder(silhouette[y:y+h, x:x+w], 1, 1, 1, 1, cv2.BORDER_CONSTANT)
    mask = (mask > 127).astype(np.uint8)
    _, radius, _, (cx, cy) = cv2.minMaxLoc(cv2.distanceTransform(mask, cv2.DIST_L2, 5))
    if radius < 0.25 * min(w, h):
        # Uma espira com contorno interrompido não tem o miolo preenchido.
        cv2.fillConvexPoly(mask, cv2.convexHull(cv2.findNonZero(mask)), 1)
        _, radius, _, (cx, cy) = cv2.minMaxLoc(cv2.distanceTransform(mask, cv2.DIST_L2, 5))
    if radius < 12:
        return False
    gray = cv2.cvtColor(image[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
    yy, xx = np.ogrid[:h, :w]
    core = (xx-cx+1)**2 + (yy-cy+1)**2 <= (0.70 * radius)**2
    background = np.median(gray[core])
    # Procura uma faixa clara com fundo escuro dos dois lados. Uma reta e
    # sua inversa são equivalentes, portanto meia volta cobre toda orientação.
    angle = np.deg2rad(np.arange(0, 180, 2, dtype=np.float32))[:, None, None]
    along = np.linspace(-0.52, 0.52, 27, dtype=np.float32)[None, None, :]
    offset = np.linspace(-0.66, 0.66, 67, dtype=np.float32)[None, :, None]
    dx, dy = np.cos(angle), np.sin(angle)
    mx = cx - 1 + radius * (along * dx - offset * dy)
    my = cy - 1 + radius * (along * dy + offset * dx)
    samples = cv2.remap(gray, mx.reshape(-1, 27), my.reshape(-1, 27),
                        cv2.INTER_LINEAR).reshape(mx.shape)
    # Compara a reta com duas paralelas a 10% do raio de distância.
    center = samples[:, 5:-5]
    sides = np.maximum(samples[:, :-10], samples[:, 10:])
    support = (center >= background + 32) & (center.astype(np.int16) - sides >= 22)
    return bool(np.any(support.sum(axis=2) >= 18))


class Inspector:
    def __init__(self, cfg: Config, registry: ModelRegistry):
        self.cfg = cfg
        self.registry = registry
        self.camera = CameraManager(cfg)
        self.api = APIClient(cfg)

        # Raiz das evidências.
        # Não criar mais as pastas legadas evidences/ok e evidences/ng.
        # As evidências atuais ficam em:
        # evidences/<DATA>/<MODELO>/<ok ou ng>/<arquivo.png>
        self.evidences_dir = ensure_dir(cfg.root_dir / cfg.runtime.evidences_dir)
        self._cleanup_empty_legacy_evidence_dirs()

        # Cache de referências: evita recalcular máscara/métricas a cada peça.
        # Com muitos gabaritos, isso é o que mantém a inspeção dentro de 3 a 5 segundos.
        self._reference_cache: dict[str, dict] = {}

        # Estatística dimensional do gabarito.
        # Cada referência salva vira também uma medida do modelo. Na inspeção,
        # a peça precisa bater com a forma E com as medidas medianas do gabarito.
        self._model_measurement_stats: dict[str, dict] = {}


    def _get_instance_side(self) -> str:
        """Resolve o lado da linha sem depender da interface gráfica."""
        instance_cfg = getattr(self.cfg, "instance", None)
        configured_side = (
            getattr(instance_cfg, "side", None)
            or getattr(instance_cfg, "line_side", None)
            or getattr(instance_cfg, "lado", None)
        )
        if configured_side:
            side = str(configured_side).strip().upper()
            if side in {"A", "B"}:
                return side

        try:
            line_number = int(getattr(instance_cfg, "line_number", 1) or 1)
        except Exception:
            line_number = 1

        return "A" if line_number == 1 else "B"


    def _build_external_item_id(
        self,
        model_name: str,
        piece_id: str | int | None,
    ) -> str:
        """Cria o ID único diário: MODELO_LADO_DATA_NUMERO.

        O número reinicia em 1 a cada novo dia, mas o ID completo nunca se repete
        porque a data faz parte do identificador.
        Ex.: 2504_A_20260728_1
        """
        model = str(model_name or "").strip() or "SEM_MODELO"
        raw_piece_id = str(piece_id or "").strip()
        side = self._get_instance_side()
        day_key = datetime.now().strftime("%Y%m%d")

        if raw_piece_id:
            return f"{model}_{side}_{day_key}_{raw_piece_id}"

        return f"{model}_{side}_{day_key}_{datetime.now().strftime('%H%M%S')}"

    def _cleanup_empty_legacy_evidence_dirs(self) -> None:
        """Remove somente pastas legadas vazias: evidences/ok e evidences/ng.

        Essas pastas eram criadas na inicialização do Inspector, mas não são mais
        usadas pela organização atual das evidências. Se alguma delas tiver
        arquivos antigos, ela é preservada para evitar perda de histórico.
        """
        for folder_name in ("ok", "ng"):
            legacy_dir = self.evidences_dir / folder_name
            try:
                if legacy_dir.exists() and legacy_dir.is_dir() and not any(legacy_dir.iterdir()):
                    legacy_dir.rmdir()
            except Exception:
                pass

    def _settings_path(self) -> Path:
        return self.cfg.root_dir / "configs" / "inspection_settings.json"

    def _load_inspection_settings(self) -> dict:
        defaults = {
            "version": 2,
            "reject_delay_seconds": 1.0,
            "confidence_range_enabled": False,
            "confidence_min_pct": 50.0,
            "confidence_max_pct": 90.0,
            "confidence_ranges_by_model": {},
        }
        path = self._settings_path()
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    defaults.update(data)
        except Exception:
            pass

        # Normaliza o dicionário por modelo para manter compatibilidade com
        # arquivos antigos e permitir calibração independente por modelo.
        clean_ranges = {}
        ranges = defaults.get("confidence_ranges_by_model", {})
        if isinstance(ranges, dict):
            for model_name, item in ranges.items():
                model = str(model_name or "").strip()
                if not model or not isinstance(item, dict):
                    continue
                try:
                    min_pct = float(item.get("min_pct", defaults.get("confidence_min_pct", 50.0)))
                except Exception:
                    min_pct = float(defaults.get("confidence_min_pct", 50.0))
                try:
                    max_pct = float(item.get("max_pct", defaults.get("confidence_max_pct", 90.0)))
                except Exception:
                    max_pct = float(defaults.get("confidence_max_pct", 90.0))
                min_pct = max(0.0, min(100.0, min_pct))
                max_pct = max(0.0, min(100.0, max_pct))
                if min_pct > max_pct:
                    min_pct, max_pct = max_pct, min_pct
                clean_ranges[model] = {
                    "enabled": bool(item.get("enabled", defaults.get("confidence_range_enabled", False))),
                    "min_pct": min_pct,
                    "max_pct": max_pct,
                }
        defaults["confidence_ranges_by_model"] = clean_ranges
        return defaults

    def _apply_saved_confidence_range(self, result: InspectionResult) -> InspectionResult:
        """Aplica o range salvo pela tela antes da evidência/API.

        A calibração agora é por modelo. Com range ativo, aprova somente se a
        confiança operacional ficar dentro do intervalo salvo para aquele modelo.
        Ex.: 70% a 78% => abaixo de 70 reprova e acima de 78 também reprova.
        """
        if getattr(result, "geometry_veto", ""):
            result.approved = False
            return result
        settings = self._load_inspection_settings()
        model = str(getattr(result, "model_name", "") or "").strip()
        item = None
        ranges = settings.get("confidence_ranges_by_model", {})
        if model and isinstance(ranges, dict):
            item = ranges.get(model)

        # Mesma prioridade da tela: linha + modelo, modelo, configuração global.
        instance = getattr(self.cfg, "instance", None)
        line_key = "linha_1"
        for value in (getattr(instance, "id", ""), getattr(instance, "name", "")):
            match = re.search(r"(\d+)", str(value or ""))
            if match:
                line_key = f"linha_{max(1, int(match.group(1)))}"
                break
        line_ranges = settings.get("confidence_ranges_by_line_model", {})
        by_model = line_ranges.get(line_key, {}) if isinstance(line_ranges, dict) else {}
        if isinstance(by_model, dict) and isinstance(by_model.get(model), dict):
            item = by_model[model]

        if isinstance(item, dict):
            enabled = bool(item.get("enabled", False))
            min_source = item.get("min_pct", settings.get("confidence_min_pct", 0.0))
            max_source = item.get("max_pct", settings.get("confidence_max_pct", 100.0))
        else:
            enabled = bool(settings.get("confidence_range_enabled", False))
            min_source = settings.get("confidence_min_pct", 0.0)
            max_source = settings.get("confidence_max_pct", 100.0)

        if not enabled:
            return result

        confidence_pct = self._rank(result) * 100.0
        try:
            min_pct = float(min_source)
            max_pct = float(max_source)
        except Exception:
            min_pct, max_pct = 0.0, 100.0

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        # Com range ativo, a confiança geral é o critério final de aprovação.
        # As medidas do gabarito permanecem disponíveis como diagnóstico.
        result.approved = bool(min_pct <= confidence_pct <= max_pct)

        if result.approved:
            range_status = "OK"
        elif confidence_pct < min_pct:
            range_status = "NG_ABAIXO_DO_MINIMO"
        else:
            range_status = "NG_ACIMA_DO_MAXIMO"

        result.reasons.append(
            f"range_modelo_{model}:{range_status}:{confidence_pct:.1f}% "
            f"intervalo {min_pct:.1f}% a {max_pct:.1f}%"
        )
        return result

    def open_camera(self, index: int | None = None):
        self.camera.open(index)

    def read_frame(self):
        return self.camera.read()

    def get_roi(self, frame):
        return crop_roi(frame, self.cfg.roi)

    def save_reference_from_frame(self, model_name: str, frame) -> Path:
        roi = self.get_roi(frame)
        return self.registry.save_reference(model_name, roi)

    def inspect_once(self, model_name: str, turno: str = "1", item_id: str | int | None = None) -> InspectionResult:
        frame = self.read_frame()
        return self.inspect_frame(model_name, frame, turno=turno, item_id=item_id)

    def warmup_model_cache(self, model_name: str) -> None:
        """Prepara o cache do modelo antes da inspeção."""
        if model_name:
            self._get_reference_cache(model_name)

    def invalidate_model_cache(self, model_name: str | None = None) -> None:
        """Limpa o cache quando um gabarito novo é salvo ou removido."""
        if model_name:
            self._reference_cache.pop(model_name, None)
            self._model_measurement_stats.pop(model_name, None)
        else:
            self._reference_cache.clear()
            self._model_measurement_stats.clear()

    def _make_refs_signature(self, refs: list[Path]) -> tuple:
        signature = []
        for ref in refs:
            try:
                stat = ref.stat()
                signature.append((str(ref), int(stat.st_mtime_ns), int(stat.st_size)))
            except Exception:
                signature.append((str(ref), 0, 0))
        return tuple(signature)

    def _get_reference_cache(self, model_name: str) -> list[dict]:
        refs = self.registry.get_references(model_name)
        if not refs:
            raise RuntimeError(f"Modelo '{model_name}' não possui referências.")

        signature = self._make_refs_signature(refs)
        cached = self._reference_cache.get(model_name)
        if cached and cached.get("signature") == signature:
            return cached.get("items", [])

        items: list[dict] = []
        for ref_path in refs:
            ref_bgr = imread_unicode(ref_path)
            if ref_bgr is None:
                continue

            ref_opening_mask = metric_capillary_mask(ref_bgr, self.cfg.binarization)
            ref_mask = self._fill_main_capillary_silhouette(ref_opening_mask)
            ref_features = self._build_fast_features(ref_mask, opening_mask=ref_opening_mask)
            items.append({
                "path": ref_path,
                "bgr": ref_bgr,
                "mask": ref_mask,
                "features": ref_features,
            })

        if not items:
            raise RuntimeError("As referências existem, mas nenhuma pôde ser lida. Verifique caminho com acentos/Unicode.")

        model_stats = self._build_model_measurement_stats(items)
        for item in items:
            item["model_stats"] = model_stats

        self._reference_cache[model_name] = {"signature": signature, "items": items, "model_stats": model_stats}
        self._model_measurement_stats[model_name] = model_stats
        return items

    def _median(self, values: list[float]) -> float:
        clean = [float(v) for v in values if v is not None and float(v) > 0]
        if not clean:
            return 0.0
        return float(np.median(np.array(clean, dtype=np.float32)))

    def _build_model_measurement_stats(self, items: list[dict]) -> dict:
        """Calcula as medidas medianas do gabarito usando o módulo organizado de métricas."""
        return metric_build_model_measurement_stats(items)

    def _build_fast_features(self, mask: np.ndarray, opening_mask: np.ndarray | None = None) -> dict:
        """Extrai métricas rápidas da peça usando vision/capillary_metrics.py.

        Além da máscara preenchida usada nas métricas antigas, agora guardamos
        também uma assinatura de CONTORNO EXTERNO. Ela é essencial para o caso
        real observado no modelo 2501: a mesma peça pode aparecer com o furo
        interno mais aberto/preto quando entra rotacionada. Nesse caso a área
        preenchida muda muito, mas o contorno externo continua batendo com o
        gabarito.
        """
        features = metric_build_fast_features(mask, canvas_size=192, opening_mask=opening_mask)
        try:
            outline = self._external_outline_mask(mask)
            outline_norm = metric_normalize_mask_canvas(outline, canvas_size=192)
            features["outline_mask"] = outline
            features["outline_norm"] = outline_norm
            features["outline_norm_variants"] = metric_normalized_variants(outline_norm, canvas_size=192)
        except Exception:
            features["outline_mask"] = None
            features["outline_norm"] = None
            features["outline_norm_variants"] = []
        return features

    def _normalized_variants(self, norm: np.ndarray) -> list[tuple[str, np.ndarray]]:
        return metric_normalized_variants(norm, canvas_size=192)

    def _best_normalized_match(self, ref_features: dict, candidate_features: dict, model_name=None) -> dict:
        return metric_best_normalized_match(ref_features, candidate_features)

    def _external_outline_mask(self, mask: np.ndarray) -> np.ndarray:
        """Cria uma assinatura só do contorno externo do capilar.

        Isso remove a influência do preenchimento do furo interno, brilho e
        sombra. É diferente da máscara de área: aqui interessa a linha externa
        da peça já segmentada.
        """
        try:
            if mask is None or getattr(mask, "size", 0) == 0:
                return np.zeros((1, 1), dtype=np.uint8)

            binary = (mask > 0).astype(np.uint8) * 255
            kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel_close, iterations=1)

            cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            outline = np.zeros_like(binary)
            if not cnts:
                return outline

            areas = [float(cv2.contourArea(c)) for c in cnts]
            max_area = max(areas) if areas else 0.0
            kept = []
            for contour, area in zip(cnts, areas):
                if area >= max(25.0, max_area * 0.08):
                    kept.append(contour)
            if not kept:
                kept = [cnts[int(np.argmax(np.array(areas, dtype=np.float32)))]]

            # Traço grosso para tolerar pequenos deslocamentos depois da rotação.
            cv2.drawContours(outline, kept, -1, 255, thickness=7)
            outline = cv2.morphologyEx(outline, cv2.MORPH_CLOSE, np.ones((5, 5), dtype=np.uint8), iterations=1)
            return outline
        except Exception:
            try:
                return (mask > 0).astype(np.uint8) * 255
            except Exception:
                return np.zeros((1, 1), dtype=np.uint8)

    def _outline_match_score(self, a: np.ndarray, b: np.ndarray) -> float:
        """Compara dois contornos normalizados com tolerância a deslocamento."""
        try:
            aa = (a > 0).astype(np.uint8) * 255
            bb = (b > 0).astype(np.uint8) * 255
            if cv2.countNonZero(aa) == 0 or cv2.countNonZero(bb) == 0:
                return 0.0

            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
            ad = cv2.dilate(aa, kernel, iterations=1) > 0
            bd = cv2.dilate(bb, kernel, iterations=1) > 0
            a0 = aa > 0
            b0 = bb > 0

            inter_dil = float(np.logical_and(ad, bd).sum())
            union_dil = float(np.logical_or(ad, bd).sum())
            iou_dil = inter_dil / union_dil if union_dil > 0 else 0.0

            # Cobertura cruzada: quanto do contorno B cai perto do A e vice-versa.
            cover_b_by_a = float(np.logical_and(ad, b0).sum()) / max(1.0, float(b0.sum()))
            cover_a_by_b = float(np.logical_and(bd, a0).sum()) / max(1.0, float(a0.sum()))
            coverage = min(cover_b_by_a, cover_a_by_b)

            return float(max(0.0, min(1.0, iou_dil * 0.45 + coverage * 0.55)))
        except Exception:
            return 0.0

    def _best_outline_match(self, ref_features: dict, candidate_features: dict) -> dict:
        """Melhor encaixe por contorno externo entre rotações/espelhamentos."""
        ref_variants = ref_features.get("outline_norm_variants") or []
        cur_variants = candidate_features.get("outline_norm_variants") or []
        best = {"score": 0.0, "ref_name": "outline_ref", "cur_name": "outline_cur"}
        try:
            for ref_name, ref_bin in ref_variants:
                if ref_bin is None:
                    continue
                for cur_name, cur_bin in cur_variants:
                    if cur_bin is None:
                        continue
                    score = self._outline_match_score(ref_bin, cur_bin)
                    if score > best["score"]:
                        best = {"score": float(score), "ref_name": ref_name, "cur_name": cur_name}
        except Exception:
            pass
        return best

    def _normalize_approved_reasons(self, result: InspectionResult) -> InspectionResult:
        """Evita evidência APROVADA com motivo textual de reprovação.

        Sinais dimensionais leves continuam registrados, mas passam a ser
        marcados como ALERTA quando a decisão combinada confirmou a peça.
        """
        if not bool(getattr(result, "approved", False)):
            return result

        diagnostic_prefixes = (
            "perimetro_menor_que_gabarito:",
            "area_menor_que_gabarito:",
            "comprimento_menor_que_gabarito:",
            "comprimento_rotacionado_menor:",
        )
        normalized = []
        for reason in list(getattr(result, "reasons", []) or []):
            text = str(reason or "")
            if text.startswith(diagnostic_prefixes):
                normalized.append(f"ALERTA_DIAGNOSTICO:{text}")
            else:
                normalized.append(text)
        result.reasons = normalized
        return result


    def _align_candidate_to_canonical(self, image: np.ndarray, opening_mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        """Alinha a peça pela orientação do maior contorno.

        A esteira pode entregar a mesma peça em qualquer rotação. Esta rotina
        encontra o eixo principal com minAreaRect, gira a imagem para uma
        orientação canônica e retorna também a máscara alinhada.
        """
        try:
            binary = (opening_mask > 0).astype(np.uint8) * 255
            cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts:
                return image, binary, 0.0

            contour = max(cnts, key=cv2.contourArea)
            if float(cv2.contourArea(contour)) <= 0.0:
                return image, binary, 0.0

            rect = cv2.minAreaRect(contour)
            (_, _), (rw, rh), angle = rect
            if rw < rh:
                angle = angle + 90.0

            h, w = image.shape[:2]
            center = (w / 2.0, h / 2.0)
            matrix = cv2.getRotationMatrix2D(center, angle, 1.0)

            aligned_image = cv2.warpAffine(
                image,
                matrix,
                (w, h),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(0, 0, 0),
            )
            aligned_opening = cv2.warpAffine(
                binary,
                matrix,
                (w, h),
                flags=cv2.INTER_NEAREST,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=0,
            )
            return aligned_image, aligned_opening, float(angle)
        except Exception:
            return image, opening_mask, 0.0


    def inspect_frame(self, model_name: str, frame, turno: str = "1", item_id: str | int | None = None) -> InspectionResult:
        started = time.perf_counter()
        roi_current = self.get_roi(frame)
        refs_data = self._get_reference_cache(model_name)

        cur_opening_mask = metric_capillary_mask(roi_current, self.cfg.binarization)
        cur_mask = self._fill_main_capillary_silhouette(cur_opening_mask)
        cur_features = self._build_fast_features(cur_mask, opening_mask=cur_opening_mask)

        cur_mask_hflip = cv2.flip(cur_mask, 1)
        cur_opening_mask_hflip = cv2.flip(cur_opening_mask, 1)
        cur_features_hflip = self._build_fast_features(
            cur_mask_hflip,
            opening_mask=cur_opening_mask_hflip,
        )
        roi_hflip = cv2.flip(roi_current, 1)

        # Alinhamento real independente da posição/rotação na esteira.
        roi_aligned, aligned_opening_mask, aligned_angle = self._align_candidate_to_canonical(
            roi_current,
            cur_opening_mask,
        )
        aligned_mask = self._fill_main_capillary_silhouette(aligned_opening_mask)
        aligned_features = self._build_fast_features(
            aligned_mask,
            opening_mask=aligned_opening_mask,
        )

        roi_aligned_hflip = cv2.flip(roi_aligned, 1)
        aligned_opening_hflip = cv2.flip(aligned_opening_mask, 1)
        aligned_mask_hflip = cv2.flip(aligned_mask, 1)
        aligned_features_hflip = self._build_fast_features(
            aligned_mask_hflip,
            opening_mask=aligned_opening_hflip,
        )

        best_result: InspectionResult | None = None
        best_visuals: dict | None = None

        # Modo rápido: compara máscara atual contra referências já cacheadas.
        # Não usa ORB/alignment pesado na esteira.
        for ref_data in refs_data:
            for candidate_name, candidate_bgr, candidate_features, extra_reasons in (
                (
                    "aligned_canonical_fast",
                    roi_aligned,
                    aligned_features,
                    ["fast_cached", f"alinhamento_canonico:{aligned_angle:.1f}"],
                ),
                (
                    "aligned_canonical_hflip_fast",
                    roi_aligned_hflip,
                    aligned_features_hflip,
                    ["fast_cached", "flip_h", f"alinhamento_canonico:{aligned_angle:.1f}"],
                ),
                ("raw_fast", roi_current, cur_features, ["fast_cached", "fallback_sem_alinhamento"]),
                ("raw_hflip_fast", roi_hflip, cur_features_hflip, ["fast_cached", "flip_h", "fallback_sem_alinhamento"]),
            ):
                result, visuals = self._evaluate_fast_candidate(
                    model_name=model_name,
                    ref_data=ref_data,
                    candidate_bgr=candidate_bgr,
                    candidate_features=candidate_features,
                    extra_reasons=extra_reasons,
                    comparison_mode=candidate_name,
                )

                if best_result is None or self._rank(result) > self._rank(best_result):
                    best_result = result
                    best_visuals = visuals

                # Se já encontrou um OK muito forte, não precisa varrer todas as referências.
                if result.approved and self._rank(result) >= 0.72:
                    best_result = result
                    best_visuals = visuals
                    break
            if best_result is not None and best_result.approved and self._rank(best_result) >= 0.72:
                break

        if best_result is None or best_visuals is None:
            raise RuntimeError("Nenhuma referência válida encontrada.")

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        best_result.elapsed_ms = float(elapsed_ms)
        best_result.item_id = str(item_id) if item_id is not None else None
        best_result.external_item_id = self._build_external_item_id(
            best_result.model_name,
            best_result.item_id,
        )

        # Disponibiliza a última atividade produtiva para o heartbeat da Etapa 2.
        # O atributo é atualizado assim que a decisão visual termina, sem esperar
        # gravação de evidência ou comunicação com a API.
        self.last_inspection_at = datetime.now()
        best_result.reasons.append(f"tempo_teste_ms:{elapsed_ms:.0f}")
        if best_result.item_id:
            best_result.reasons.append(f"item_id:{best_result.item_id}")

        if model_name == "2517" and crosses_coil_center(roi_current, cur_mask):
            best_result.geometry_veto = "2517: possível ponta torta cruzando o centro da espira"
            best_result.reasons.insert(0, best_result.geometry_veto)
        best_result = self._apply_saved_confidence_range(best_result)
        best_result = self._normalize_approved_reasons(best_result)

        # O resultado visual precisa voltar para a tela em até 2 segundos.
        # Evidência e API podem demorar por disco/rede; por isso ficam em segundo plano.
        best_result.evidence_path = None
        is_inconclusive = any(
            str(reason).startswith("captura_inconclusiva_segmentacao:")
            for reason in (best_result.reasons or [])
        )
        if not is_inconclusive:
            self._save_evidence_and_post_async(
                result=best_result,
                visuals=best_visuals,
                turno=turno,
            )
        return best_result

    def _clone_result_for_background(self, result: InspectionResult) -> InspectionResult:
        """Cria uma cópia simples para a thread de evidência/API."""
        return InspectionResult(
            approved=bool(result.approved),
            model_name=str(result.model_name),
            best_reference=result.best_reference,
            score_iou=float(result.score_iou),
            area_diff_ratio=float(result.area_diff_ratio),
            hu_distance=float(result.hu_distance),
            match_count=int(result.match_count),
            inlier_ratio=float(result.inlier_ratio),
            reasons=list(result.reasons or []),
            elapsed_ms=float(result.elapsed_ms),
            evidence_path=result.evidence_path,
            item_id=result.item_id,
            external_item_id=result.external_item_id,
        )

    def _ensure_background_result_worker(self) -> None:
        """Garante uma fila única para evidência/API.

        Antes era criada uma thread por peça. Em esteira rápida, várias threads
        fazendo disco/rede ao mesmo tempo podem causar microtravadas. Agora o
        resultado visual/contagem volta imediatamente e a evidência/API seguem
        em fila única de baixa prioridade.
        """
        try:
            worker = getattr(self, "_background_result_worker_thread", None)
            if worker is not None and worker.is_alive():
                return

            if not hasattr(self, "_background_result_queue") or self._background_result_queue is None:
                self._background_result_queue = queue.Queue(maxsize=250)

            self._background_result_stop = threading.Event()
            worker = threading.Thread(
                target=self._background_result_worker_loop,
                name="TuboVisionResultWriter",
                daemon=True,
            )
            self._background_result_worker_thread = worker
            worker.start()
            if logger is not None:
                logger.info("INSPECTION", "Fila de evidência/API iniciada")
        except Exception as exc:
            if logger is not None:
                logger.exception("INSPECTION", "Falha ao iniciar fila de evidência/API", exc)

    def _background_result_worker_loop(self) -> None:
        while True:
            try:
                q = getattr(self, "_background_result_queue", None)
                if q is None:
                    time.sleep(0.2)
                    continue

                result_bg, visuals_bg, turno = q.get(timeout=0.5)
            except queue.Empty:
                try:
                    last_flush = float(
                        getattr(self, "_last_pending_api_flush_ts", 0.0) or 0.0
                    )
                    now = time.time()
                    if now - last_flush >= 10.0:
                        self._last_pending_api_flush_ts = now
                        self._flush_pending_api_results(max_items=100)
                except Exception:
                    pass
                continue
            except Exception:
                time.sleep(0.1)
                continue

            try:
                try:
                    evidence_path = self._save_evidence(
                        model_name=result_bg.model_name,
                        ref_bgr=visuals_bg["ref_bgr"],
                        cur_bgr=visuals_bg["cur_bgr"],
                        ref_bin=visuals_bg["ref_bin"],
                        cur_bin=visuals_bg["cur_bin"],
                        approved=result_bg.approved,
                        confidence=self._rank(result_bg),
                        elapsed_ms=result_bg.elapsed_ms,
                        result=result_bg,
                        item_id=result_bg.item_id,
                    )
                    result_bg.evidence_path = evidence_path
                except Exception as exc:
                    result_bg.reasons.append(f"evidencia_async_erro:{exc}")
                    if logger is not None:
                        logger.exception("INSPECTION", "Falha ao salvar evidência em segundo plano", exc)

                try:
                    # _post_result persiste em disco quando a API estiver offline.
                    # O APIClient continua controlando o cooldown de rede.
                    self._post_result(result_bg, turno=turno)
                except Exception as exc:
                    if logger is not None:
                        logger.exception("API", "Falha ao enviar resultado em segundo plano", exc)
            finally:
                try:
                    q.task_done()
                except Exception:
                    pass

    def _save_evidence_and_post_async(self, result: InspectionResult, visuals: dict, turno: str = "1") -> None:
        """Salva evidência e envia API sem bloquear o resultado da esteira."""
        result_bg = self._clone_result_for_background(result)
        visuals_bg = dict(visuals or {})

        try:
            self._ensure_background_result_worker()
            q = getattr(self, "_background_result_queue", None)
            if q is None:
                raise RuntimeError("fila de evidência não inicializada")

            try:
                q.put_nowait((result_bg, visuals_bg, turno))
            except queue.Full:
                # Produção sem delay: não bloquear a inspeção se disco/API atrasar.
                # Remove o item mais antigo e coloca o mais recente.
                try:
                    q.get_nowait()
                    q.task_done()
                except Exception:
                    pass
                try:
                    q.put_nowait((result_bg, visuals_bg, turno))
                    if logger is not None:
                        logger.warning("INSPECTION", "Fila de evidências cheia; evidência antiga descartada para não travar produção")
                except Exception:
                    if logger is not None:
                        logger.error("INSPECTION", "Fila de evidências cheia; resultado atual ficou apenas na contagem local")
        except Exception as exc:
            if logger is not None:
                logger.exception("INSPECTION", "Falha ao enfileirar evidência/API", exc)

    def _rank(self, result: InspectionResult) -> float:
        """Calcula a confiança operacional exibida no sistema.

        O Hu Moments continua registrado como parâmetro, mas não pode derrubar
        sozinho uma peça visualmente igual ao gabarito. Em produção, reflexo no
        cobre, rotação e pequenas falhas de segmentação fazem o Hu oscilar muito.
        Por isso a confiança final dá prioridade para forma/IoU e área.
        """
        penalty = 0.0
        if any("raw_fallback" in str(r) for r in result.reasons):
            penalty += 0.02
        if any("flip_h" in str(r) for r in result.reasons):
            penalty += 0.005

        shape_similarity = max(0.0, min(1.0, float(result.score_iou or 0.0)))
        area_similarity = max(0.0, min(1.0, 1.0 - float(result.area_diff_ratio or 0.0)))
        # Distância zero é uma correspondência exata, não uma medida ausente.
        distance = 1.0 if result.hu_distance is None else result.hu_distance
        hu_similarity = max(0.0, min(1.0, 1.0 - min(float(distance), 1.0)))
        inlier_similarity = max(0.0, min(1.0, float(result.inlier_ratio or 0.0)))

        confidence = (
            shape_similarity * 0.50
            + area_similarity * 0.35
            + hu_similarity * 0.10
            + inlier_similarity * 0.05
            - penalty
        )
        return float(max(0.0, min(1.0, confidence)))

    def _compare_against_reference(self, model_name: str, ref_path: Path, ref_bgr, roi_current) -> tuple[InspectionResult, dict]:
        # MODO RÁPIDO PARA ESTEIRA:
        # O alinhamento por features é pesado porque roda várias vezes para cada referência.
        # Para produção em tempo real, com a câmera fixa e a ROI já configurada, usamos
        # comparação direta da peça + espelhamento horizontal. Isso deixa o teste muito
        # mais rápido e evita congestionar a esteira.
        roi_hflip = cv2.flip(roi_current, 1)

        fast_align = SimpleNamespace(
            success=True,
            warped=None,
            match_count=0,
            inlier_ratio=0.0,
            debug_message="fast_mode_sem_alignment",
        )

        candidates: list[tuple[str, np.ndarray, list[str], object]] = []
        candidates.append(("raw", roi_current, ["fast_mode"], fast_align))
        candidates.append(("raw_hflip", roi_hflip, ["fast_mode", "flip_h"], fast_align))

        best_local_result: InspectionResult | None = None
        best_local_visuals: dict | None = None

        for mode_name, candidate_bgr, extra_reasons, candidate_align in candidates:
            result, visuals = self._evaluate_candidate(
                model_name=model_name,
                ref_path=ref_path,
                ref_bgr=ref_bgr,
                candidate_bgr=candidate_bgr,
                align=candidate_align,
                extra_reasons=extra_reasons,
                comparison_mode=mode_name,
            )

            if best_local_result is None or self._rank(result) > self._rank(best_local_result):
                best_local_result = result
                best_local_visuals = visuals

        if best_local_result is None or best_local_visuals is None:
            raise RuntimeError("Falha ao comparar a referência.")

        return best_local_result, best_local_visuals

    def _is_warp_usable(self, ref_bgr, warped) -> bool:
        if warped is None:
            return False

        ref_h, ref_w = ref_bgr.shape[:2]
        warp_h, warp_w = warped.shape[:2]
        if ref_h != warp_h or ref_w != warp_w:
            return False

        gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY) if warped.ndim == 3 else warped
        non_black_ratio = float((gray > 8).sum()) / max(1, gray.size)
        if non_black_ratio < 0.70:
            return False

        ref_bin = self._capillary_mask(ref_bgr)
        warp_bin = self._capillary_mask(warped)

        ref_area = float((ref_bin > 0).sum())
        warp_area = float((warp_bin > 0).sum())
        if ref_area <= 0 or warp_area <= 0:
            return False

        area_ratio = warp_area / max(1.0, ref_area)
        if area_ratio < 0.55 or area_ratio > 1.85:
            return False

        return True

    def _capillary_mask(self, image: np.ndarray) -> np.ndarray:
        """Segmenta o capilar e normaliza a silhueta externa para inspeção.

        Problema observado no modelo 2501:
        a mesma peça, quando entra mais rotacionada, pode gerar uma máscara com
        o furo interno do tubo aberto/preto em um frame e preenchido em outro.
        Isso derruba artificialmente área, IoU e confiança, mesmo sendo a mesma
        peça. Para a decisão industrial, o que deve pesar é a silhueta externa
        do capilar e suas medidas reais, não a variação de preenchimento do
        brilho/furo interno causada pela posição.

        Por isso, depois da segmentação robusta, preenchemos a silhueta externa
        do maior objeto. Assim referências e peças inspecionadas entram na
        comparação com o mesmo padrão, tolerando rotação/posição diferente.
        """
        base = metric_capillary_mask(image, self.cfg.binarization)
        return self._fill_main_capillary_silhouette(base)

    def _fill_main_capillary_silhouette(self, mask: np.ndarray) -> np.ndarray:
        """Preenche a silhueta externa do maior capilar sem deixar buracos internos
        causados por reflexo/rotação influenciarem a comparação.
        """
        try:
            if mask is None or getattr(mask, "size", 0) == 0:
                return mask

            binary = (mask > 0).astype(np.uint8) * 255

            # Fecha pequenas falhas na borda antes de localizar a silhueta.
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)

            cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts:
                return binary

            # Mantém somente o maior objeto: evita que sujeira/brilho da esteira
            # entre na comparação do gabarito.
            contour = max(cnts, key=cv2.contourArea)
            area = float(cv2.contourArea(contour))
            if area <= 0:
                return binary

            filled = np.zeros_like(binary)
            cv2.drawContours(filled, [contour], -1, 255, thickness=-1)

            # Suaviza borda discretamente sem alterar muito o tamanho real.
            filled = cv2.morphologyEx(filled, cv2.MORPH_OPEN, np.ones((3, 3), dtype=np.uint8), iterations=1)
            return filled
        except Exception:
            return mask

    def _skeletonize_mask(self, mask: np.ndarray) -> np.ndarray:
        return metric_skeletonize_mask(mask)

    def _wire_length_metrics(self, mask: np.ndarray) -> dict:
        return metric_wire_length_metrics(mask)

    def _skeleton_metrics(self, mask: np.ndarray) -> dict:
        return metric_skeleton_metrics(mask)

    def _raw_mask_metrics(self, mask: np.ndarray) -> dict:
        return metric_raw_mask_metrics(mask)

    def _relative_diff(self, a: float, b: float) -> float:
        return metric_relative_diff(a, b)


    def _localized_tip_short_ratio(self, ref_bin: np.ndarray, cur_bin: np.ndarray) -> float:
        """
        Detecta corte localizado em uma das pontas do capilar.

        Motivo:
        alguns cortes pequenos não alteram muito área, perímetro ou comprimento
        rotacionado total. Eles aparecem como uma ponta localmente mais curta
        quando comparamos a máscara atual com a máscara do gabarito já
        normalizada/alinhada.

        Retorna:
        0.00 = sem evidência de ponta menor
        0.10 = aproximadamente 10% de encurtamento local na ponta
        """
        try:
            ref_mask = (ref_bin > 0).astype(np.uint8)
            cur_mask = (cur_bin > 0).astype(np.uint8)

            def bbox(mask: np.ndarray):
                ys, xs = np.where(mask > 0)
                if len(xs) == 0 or len(ys) == 0:
                    return None
                return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

            def side_zones(mask: np.ndarray):
                box = bbox(mask)
                if box is None:
                    return []

                x0, y0, x1, y1 = box
                w = max(1, x1 - x0)
                h = max(1, y1 - y0)
                zone_w = max(4, int(w * 0.22))

                zones = []
                for side in ("left", "right"):
                    if side == "left":
                        xa, xb = x0, min(x1, x0 + zone_w)
                    else:
                        xa, xb = max(x0, x1 - zone_w), x1

                    sub = mask[:, xa:xb] > 0
                    yy, _ = np.where(sub)

                    if len(yy) == 0:
                        zones.append({
                            "top": float(h),
                            "bottom": 0.0,
                            "height": 0.0,
                        })
                    else:
                        top = float(int(yy.min()) - y0)
                        bottom = float(int(yy.max()) - y0 + 1)
                        zones.append({
                            "top": top,
                            "bottom": bottom,
                            "height": max(0.0, bottom - top),
                        })

                return zones

            ref_zones = side_zones(ref_mask)
            cur_zones = side_zones(cur_mask)

            if len(ref_zones) != 2 or len(cur_zones) != 2:
                return 0.0

            scores: list[float] = []

            for ref_zone, cur_zone in zip(ref_zones, cur_zones):
                ref_height = max(1.0, float(ref_zone["height"]))
                cur_height = max(0.0, float(cur_zone["height"]))

                top_short = max(0.0, float(cur_zone["top"]) - float(ref_zone["top"])) / ref_height
                bottom_short = max(0.0, float(ref_zone["bottom"]) - float(cur_zone["bottom"])) / ref_height
                height_short = max(0.0, ref_height - cur_height) / ref_height

                # Usa o maior sinal local.
                # top_short: ponta superior mais curta.
                # bottom_short: ponta inferior mais curta.
                # height_short: ponta inteira mais curta.
                scores.append(max(top_short, bottom_short, height_short))

            return float(max(scores)) if scores else 0.0
        except Exception:
            return 0.0


    def _paired_tip_short_ratio(self, ref_bin: np.ndarray, cur_bin: np.ndarray) -> float:
        """Mede encurtamento localizado de uma das duas pontas.

        Funciona com a abertura da peça tanto à esquerda quanto à direita.
        Compara separadamente as pontas superior e inferior e normaliza pelo
        tamanho da própria referência.
        """
        try:
            ref_mask = (ref_bin > 0).astype(np.uint8)
            cur_mask = (cur_bin > 0).astype(np.uint8)

            def bbox(mask: np.ndarray):
                ys, xs = np.where(mask > 0)
                if len(xs) == 0 or len(ys) == 0:
                    return None
                return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

            ref_box = bbox(ref_mask)
            cur_box = bbox(cur_mask)
            if ref_box is None or cur_box is None:
                return 0.0

            def side_tip_reaches(mask: np.ndarray, box, side: str):
                x0, y0, x1, y1 = box
                w = max(1, x1 - x0)
                h = max(1, y1 - y0)

                top_a = y0 + int(h * 0.05)
                top_b = y0 + int(h * 0.42)
                bot_a = y0 + int(h * 0.58)
                bot_b = y0 + int(h * 0.95)

                if side == "right":
                    sx0 = x0 + int(w * 0.42)
                    sx1 = x1
                    top_ys, top_xs = np.where(mask[top_a:top_b, sx0:sx1] > 0)
                    bot_ys, bot_xs = np.where(mask[bot_a:bot_b, sx0:sx1] > 0)
                    if len(top_xs) == 0 or len(bot_xs) == 0:
                        return None
                    top_reach = float(sx0 + int(top_xs.max()) - x0) / float(w)
                    bot_reach = float(sx0 + int(bot_xs.max()) - x0) / float(w)
                else:
                    sx0 = x0
                    sx1 = x0 + int(w * 0.58)
                    top_ys, top_xs = np.where(mask[top_a:top_b, sx0:sx1] > 0)
                    bot_ys, bot_xs = np.where(mask[bot_a:bot_b, sx0:sx1] > 0)
                    if len(top_xs) == 0 or len(bot_xs) == 0:
                        return None
                    top_reach = float(x1 - (sx0 + int(top_xs.min()))) / float(w)
                    bot_reach = float(x1 - (sx0 + int(bot_xs.min()))) / float(w)

                return top_reach, bot_reach

            best_score = 0.0
            for side in ("right", "left"):
                ref_reach = side_tip_reaches(ref_mask, ref_box, side)
                cur_reach = side_tip_reaches(cur_mask, cur_box, side)
                if ref_reach is None or cur_reach is None:
                    continue

                ref_top, ref_bottom = ref_reach
                cur_top, cur_bottom = cur_reach

                top_short = max(0.0, ref_top - cur_top)
                bottom_short = max(0.0, ref_bottom - cur_bottom)

                ref_balance = abs(ref_top - ref_bottom)
                cur_balance = abs(cur_top - cur_bottom)
                balance_excess = max(0.0, cur_balance - ref_balance)

                side_score = max(top_short, bottom_short, balance_excess)
                best_score = max(best_score, float(side_score))

            return float(best_score)
        except Exception:
            return 0.0


    def _evaluate_fast_candidate(
        self,
        model_name: str,
        ref_data: dict,
        candidate_bgr,
        candidate_features: dict,
        extra_reasons: list[str],
        comparison_mode: str,
    ) -> tuple[InspectionResult, dict]:
        ref_features = ref_data["features"]
        ref_raw_metrics = ref_features["raw"]
        cur_raw_metrics = candidate_features["raw"]
        model_stats = ref_data.get("model_stats", {}) or {}

        raw_area_diff_ratio = self._relative_diff(ref_raw_metrics["area"], cur_raw_metrics["area"])
        raw_width_diff_ratio = self._relative_diff(ref_raw_metrics["w"], cur_raw_metrics["w"])
        raw_height_diff_ratio = self._relative_diff(ref_raw_metrics["h"], cur_raw_metrics["h"])
        raw_aspect_diff_ratio = self._relative_diff(ref_raw_metrics["aspect"], cur_raw_metrics["aspect"])
        raw_extent_diff_ratio = self._relative_diff(ref_raw_metrics["extent"], cur_raw_metrics["extent"])
        raw_perimeter_diff_ratio = self._relative_diff(ref_raw_metrics["perimeter"], cur_raw_metrics["perimeter"])
        # Diferença de comprimento do fio/skeleton contra a referência atual.
        # Esta variável é usada nas regras de corte/ponta menor; antes não existia
        # no caminho rápido e causava: NameError raw_skeleton_diff_ratio.
        raw_skeleton_diff_ratio = self._relative_diff(
            ref_raw_metrics.get("wire_length", 0.0),
            cur_raw_metrics.get("wire_length", 0.0),
        )

        model_area_diff_ratio = self._relative_diff(model_stats.get("area_median", ref_raw_metrics["area"]), cur_raw_metrics["area"])
        model_perimeter_diff_ratio = self._relative_diff(model_stats.get("perimeter_median", ref_raw_metrics["perimeter"]), cur_raw_metrics["perimeter"])
        model_long_side_diff_ratio = self._relative_diff(model_stats.get("long_side_median", ref_raw_metrics.get("long_side", 0.0)), cur_raw_metrics.get("long_side", 0.0))
        model_rect_long_diff_ratio = self._relative_diff(model_stats.get("rect_long_median", ref_raw_metrics.get("rect_long", 0.0)), cur_raw_metrics.get("rect_long", 0.0))
        model_rect_short_diff_ratio = self._relative_diff(model_stats.get("rect_short_median", ref_raw_metrics.get("rect_short", 0.0)), cur_raw_metrics.get("rect_short", 0.0))
        model_wire_length_diff_ratio = self._relative_diff(model_stats.get("wire_length_median", ref_raw_metrics.get("wire_length", 0.0)), cur_raw_metrics.get("wire_length", 0.0))
        endpoint_diff = abs(float(model_stats.get("endpoint_count_median", ref_raw_metrics.get("endpoint_count", 0.0))) - float(cur_raw_metrics.get("endpoint_count", 0.0)))

        ref_opening_metrics = ref_features.get("opening", {}) or {}
        cur_opening_metrics = candidate_features.get("opening", {}) or {}
        model_opening_gap = float(
            model_stats.get("opening_gap_median", ref_opening_metrics.get("gap_px", 0.0)) or 0.0
        )
        current_opening_gap = float(cur_opening_metrics.get("gap_px", 0.0) or 0.0)
        model_opening_ratio = float(
            model_stats.get("opening_ratio_median", ref_opening_metrics.get("gap_ratio", 0.0)) or 0.0
        )
        current_opening_ratio = float(cur_opening_metrics.get("gap_ratio", 0.0) or 0.0)
        opening_gap_diff_ratio = self._relative_diff(model_opening_gap, current_opening_gap) if model_opening_gap > 0 and current_opening_gap > 0 else 0.0
        opening_gap_short_ratio = (
            (model_opening_gap - current_opening_gap) / max(1.0, model_opening_gap)
            if model_opening_gap > 0 and current_opening_gap > 0
            else 0.0
        )

        # Direção da diferença: positivo indica que a peça atual ficou MENOR que o gabarito.
        model_area_short_ratio = (float(model_stats.get("area_median", ref_raw_metrics["area"])) - float(cur_raw_metrics["area"])) / max(1.0, float(model_stats.get("area_median", ref_raw_metrics["area"])))
        model_perimeter_short_ratio = (float(model_stats.get("perimeter_median", ref_raw_metrics["perimeter"])) - float(cur_raw_metrics["perimeter"])) / max(1.0, float(model_stats.get("perimeter_median", ref_raw_metrics["perimeter"])))
        model_long_side_short_ratio = (float(model_stats.get("long_side_median", ref_raw_metrics.get("long_side", 0.0))) - float(cur_raw_metrics.get("long_side", 0.0))) / max(1.0, float(model_stats.get("long_side_median", ref_raw_metrics.get("long_side", 0.0))))
        model_rect_long_short_ratio = (float(model_stats.get("rect_long_median", ref_raw_metrics.get("rect_long", 0.0))) - float(cur_raw_metrics.get("rect_long", 0.0))) / max(1.0, float(model_stats.get("rect_long_median", ref_raw_metrics.get("rect_long", 0.0))))
        model_rect_short_short_ratio = (float(model_stats.get("rect_short_median", ref_raw_metrics.get("rect_short", 0.0))) - float(cur_raw_metrics.get("rect_short", 0.0))) / max(1.0, float(model_stats.get("rect_short_median", ref_raw_metrics.get("rect_short", 0.0))))
        model_wire_length_short_ratio = (float(model_stats.get("wire_length_median", ref_raw_metrics.get("wire_length", 0.0))) - float(cur_raw_metrics.get("wire_length", 0.0))) / max(1.0, float(model_stats.get("wire_length_median", ref_raw_metrics.get("wire_length", 0.0))))

        best_norm_match = self._best_normalized_match(ref_features, candidate_features, model_name)
        ref_bin = best_norm_match["ref_bin"]
        cur_bin = best_norm_match["cur_bin"]

        iou = float(best_norm_match["iou"])
        area_diff_ratio = float(best_norm_match["area_diff"])
        hu_distance = float(best_norm_match["hu"])
        localized_tip_short_ratio = self._localized_tip_short_ratio(ref_bin, cur_bin)
        paired_tip_short_ratio = self._paired_tip_short_ratio(ref_bin, cur_bin)

        # Match extra por contorno externo: corrige falso NG quando a mesma
        # peça entra rotacionada e o furo interno altera a área preenchida.
        best_outline_match = self._best_outline_match(ref_features, candidate_features)
        outline_similarity = float(best_outline_match.get("score", 0.0) or 0.0)

        reasons: list[str] = list(extra_reasons)

        # MODO BALANCEADO PARA ESTEIRA:
        # 97% literal ficou rígido demais porque pequenas variações de luz,
        # reflexo, posição e segmentação mudam alguns pixels da máscara.
        # Aqui mantemos inspeção rápida e segura: aprova peças realmente iguais,
        # mas ainda reprova corte, ponta menor, peça torta ou modelo diferente.
        # Critérios após alinhamento/normalização por melhor orientação.
        # A peça correta pode mudar de posição/rotação, então forma e medidas
        # invariantes devem ter prioridade sobre largura/altura do bbox comum.
        min_iou_required = 0.28
        max_area_diff_allowed = 0.42
        max_hu_allowed = 0.62
        min_confidence_required = 0.60

        max_raw_area_diff_allowed = 0.36
        max_raw_width_diff_allowed = 0.45
        max_raw_height_diff_allowed = 0.45
        max_raw_aspect_diff_allowed = 0.70
        max_raw_extent_diff_allowed = 0.48

        # Corte costuma aparecer como diferença de perímetro/área/proporção.
        # A tolerância aqui precisa ser maior que 3%, porque a borda metálica
        # varia com brilho e posição, mas ainda pega corte real.
        max_raw_perimeter_diff_allowed = 0.16

        # Travas dimensionais contra o gabarito inteiro.
        # Usamos tolerância industrial prática em vez de 97% literal.
        # O corte real normalmente passa desses limites combinados.
        max_model_area_diff_allowed = 0.20
        max_model_perimeter_diff_allowed = 0.10
        max_model_long_side_diff_allowed = 0.10
        max_model_rect_long_diff_allowed = 0.10
        # Comprimento real do fio/skeleton: principal trava para ponta cortada.
        max_model_wire_length_diff_allowed = 0.075

        min_short_area_ratio = 0.10
        min_short_perimeter_ratio = 0.08
        min_short_long_side_ratio = 0.08
        min_short_rect_long_ratio = 0.08
        min_short_wire_length_ratio = 0.055

        shape_similarity_tmp = float(iou)
        area_similarity_tmp = max(0.0, 1.0 - float(area_diff_ratio))
        hu_similarity_tmp = max(0.0, 1.0 - min(float(hu_distance), 1.0))
        dimension_similarity_tmp = min(
            max(0.0, 1.0 - min(float(model_rect_long_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_rect_short_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_area_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_perimeter_diff_ratio), 1.0)),
        )

        # Confiança operacional: forma + área + dimensão estável.
        # Hu entra com peso baixo, pois é instável com reflexo/rotação.
        score = (
            shape_similarity_tmp * 0.42
            + area_similarity_tmp * 0.30
            + dimension_similarity_tmp * 0.20
            + hu_similarity_tmp * 0.08
        )

        dimensional_similarity_97 = min(
            1.0 - min(model_perimeter_diff_ratio, 1.0),
            1.0 - min(model_long_side_diff_ratio, 1.0),
            1.0 - min(model_rect_long_diff_ratio, 1.0),
            1.0 - min(model_rect_short_diff_ratio, 1.0),
            1.0 - min(model_wire_length_diff_ratio, 1.0),
        )

        approved = True
        real_size_failures: list[str] = []
        cut_failures: list[str] = []

        if raw_area_diff_ratio > max_raw_area_diff_allowed:
            real_size_failures.append(f"tamanho_real_diferente:{raw_area_diff_ratio:.2f}")
        # Largura/altura/proporção do bounding box comum mudam muito quando a
        # peça gira. Por isso elas aparecem como diagnóstico, mas não reprovam
        # sozinhas a mesma peça em outra posição.
        axis_size_warnings: list[str] = []
        if raw_width_diff_ratio > max_raw_width_diff_allowed:
            axis_size_warnings.append(f"largura_real_diferente:{raw_width_diff_ratio:.2f}")
        if raw_height_diff_ratio > max_raw_height_diff_allowed:
            axis_size_warnings.append(f"altura_real_diferente:{raw_height_diff_ratio:.2f}")
        if raw_aspect_diff_ratio > max_raw_aspect_diff_allowed:
            axis_size_warnings.append(f"proporcao_real_diferente:{raw_aspect_diff_ratio:.2f}")
        if raw_extent_diff_ratio > max_raw_extent_diff_allowed:
            real_size_failures.append(f"preenchimento_real_diferente:{raw_extent_diff_ratio:.2f}")

        if raw_perimeter_diff_ratio > max_raw_perimeter_diff_allowed:
            cut_failures.append(f"perimetro_ou_corte_diferente:{raw_perimeter_diff_ratio:.2f}")

        # Trava combinada para peça menor/deformada no caminho legado.
        # Aqui não existe estatística do modelo, então não usamos variáveis de
        # mediana do gabarito para evitar erro e falso NG por rotação.
        # Não reprovar pelo bbox comum da tela no caminho legado.
        # Largura/proporção mudam quando a peça gira; a decisão principal deve
        # vir do caminho rápido com medidas rotacionadas do gabarito.
        if raw_width_diff_ratio > 0.55 and raw_aspect_diff_ratio > 0.80 and raw_skeleton_diff_ratio > 0.24:
            cut_failures.append(
                f"comprimento_diferente:{raw_skeleton_diff_ratio:.2f}"
            )

        # Proporção do bounding box comum pode explodir quando a peça muda
        # levemente de posição/ângulo ou quando o recorte visual fica diferente.
        # Por isso, ela não deve reprovar sozinha uma peça que continua batendo
        # muito bem com o gabarito na comparação normalizada. A confirmação real
        # de corte/ponta deve vir das medidas do gabarito: fio, perímetro,
        # rect_long e área.
        if raw_aspect_diff_ratio > 1.05 and raw_skeleton_diff_ratio > 0.14:
            reasons.append(f"ALERTA: proporcao_e_comprimento_variaram:{raw_aspect_diff_ratio:.2f}")

        # Comparação contra a medida padrão do gabarito.
        # Se a peça atual está menor que a mediana do modelo, provavelmente foi cortada.
        if model_area_diff_ratio > max_model_area_diff_allowed and model_area_short_ratio > min_short_area_ratio:
            cut_failures.append(f"area_menor_que_gabarito:{model_area_short_ratio:.2f}")

        if model_perimeter_diff_ratio > max_model_perimeter_diff_allowed and model_perimeter_short_ratio > min_short_perimeter_ratio:
            cut_failures.append(f"perimetro_menor_que_gabarito:{model_perimeter_short_ratio:.2f}")

        if model_long_side_diff_ratio > max_model_long_side_diff_allowed and model_long_side_short_ratio > min_short_long_side_ratio:
            cut_failures.append(f"comprimento_menor_que_gabarito:{model_long_side_short_ratio:.2f}")

        if model_rect_long_diff_ratio > max_model_rect_long_diff_allowed and model_rect_long_short_ratio > min_short_rect_long_ratio:
            cut_failures.append(f"comprimento_rotacionado_menor:{model_rect_long_short_ratio:.2f}")

        if model_wire_length_diff_ratio > max_model_wire_length_diff_allowed and model_wire_length_short_ratio > min_short_wire_length_ratio:
            cut_failures.append(f"comprimento_do_fio_menor_que_gabarito:{model_wire_length_short_ratio:.2f}")

        # Trava dimensional em 90%.
        # A peça correta pode variar por luz, posição e segmentação; abaixo de 90% reprova.
        if dimensional_similarity_97 < 0.88 and (model_perimeter_short_ratio > 0.08 or model_rect_long_short_ratio > 0.08):
            cut_failures.append(f"similaridade_dimensional_baixa:{dimensional_similarity_97:.2f}")

        if axis_size_warnings:
            reasons.extend(axis_size_warnings)
        if real_size_failures:
            reasons.extend(real_size_failures)
        if cut_failures:
            reasons.extend(cut_failures)

        # DECISÃO FINAL MAIS SEGURA PARA ESTEIRA
        # A regra anterior deixava passar peça torta quando área/perímetro eram parecidos.
        # Agora o OK só acontece se houver boa compatibilidade de DESENHO com o gabarito.
        # Hu sozinho também não reprova, porque pode variar bastante com rotação/reflexo.
        shape_similarity = float(iou)                    # 1.00 = forma idêntica
        area_similarity = max(0.0, 1.0 - float(area_diff_ratio))
        hu_similarity = max(0.0, 1.0 - min(float(hu_distance), 1.0))
        confidence_score = float(score)

        # Correção do caso real ID 117:
        # A comparação preenchida deu forma/área baixa porque o furo interno
        # apareceu diferente. Se o CONTORNO EXTERNO alinhado bate com o gabarito,
        # elevamos a confiança operacional para a faixa correta do modelo.
        outline_orientation_match = (
            outline_similarity >= 0.62
            and model_rect_long_diff_ratio <= 0.16
            and model_rect_short_diff_ratio <= 0.40
            and model_perimeter_diff_ratio <= 0.48
        )
        if outline_orientation_match:
            shape_similarity = max(shape_similarity, outline_similarity)
            # Área preenchida não pode derrubar sozinha quando o contorno externo
            # está alinhado; usamos uma área operacional moderada.
            area_similarity = max(area_similarity, min(0.92, 0.62 + outline_similarity * 0.28))
            confidence_score = max(
                confidence_score,
                min(0.98, outline_similarity * 0.78),
            )
            score = confidence_score
            reasons.append(
                f"alinhamento_contorno_ok:contorno{outline_similarity:.2f}_ref{best_outline_match.get('ref_name','')}_cur{best_outline_match.get('cur_name','')}"
            )
        else:
            reasons.append(
                f"alinhamento_contorno_baixo:contorno{outline_similarity:.2f}_ref{best_outline_match.get('ref_name','')}_cur{best_outline_match.get('cur_name','')}"
            )

        # Regras específicas de corte/torta que dependem da forma já calculada.
        # Se o comprimento do fio ficou menor e a forma não está excelente,
        # reprova mesmo que a área esteja parecida.
        if model_wire_length_short_ratio > 0.070 and shape_similarity < 0.90:
            cut_failures.append(f"ponta_cortada_comprimento_menor:{model_wire_length_short_ratio:.2f}")
        if model_wire_length_short_ratio > 0.120:
            cut_failures.append(f"ponta_cortada_forte:{model_wire_length_short_ratio:.2f}")
        if endpoint_diff >= 2 and model_wire_length_short_ratio > 0.045:
            cut_failures.append(f"pontas_diferentes_ou_corte:{endpoint_diff:.0f}")

        # Aprovação por alinhamento canônico:
        # posição e rotação não podem reprovar a mesma peça quando o contorno,
        # comprimento rotacionado, perímetro e forma continuam compatíveis.
        canonical_position_ok = (
            comparison_mode.startswith("aligned_canonical")
            and shape_similarity >= 0.76
            and outline_similarity >= 0.58
            and model_rect_long_diff_ratio <= 0.10
            and model_perimeter_diff_ratio <= 0.10
            and model_area_diff_ratio <= 0.32
        )
        if canonical_position_ok:
            confidence_score = max(confidence_score, 0.78)
            score = max(score, confidence_score)
            reasons.append(
                "gabarito_alinhado_independente_posicao:"
                f"forma{shape_similarity:.2f}_contorno{outline_similarity:.2f}_"
                f"comp{model_rect_long_diff_ratio:.2f}_perim{model_perimeter_diff_ratio:.2f}"
            )

        approved = True
        decision_failures: list[str] = []

        # 1) Corte, ponta menor e medidas reais do gabarito.
        # IMPORTANTE:
        # Uma "suspeita" de corte não pode reprovar sozinha quando a peça ainda
        # bate bem com o gabarito em forma, área e confiança. Isso estava
        # reprovando peça boa usada no próprio gabarito.
        #
        # Agora só reprova por corte quando existe sinal FORTE de medida menor
        # ou quando a suspeita vem junto com forma/confiança ruins.
        for _cf in cut_failures:
            if _cf not in reasons:
                reasons.append(_cf)

        # Proteção para referência recém-salva / peça realmente igual ao gabarito:
        # se a comparação contra uma referência específica ficou muito forte,
        # a mediana global das várias referências NÃO pode reprovar sozinha.
        #
        # Ajuste importante:
        # Peças conformes podem reprovar por variação de proporção do bbox comum.
        # Isso não é confiável para peça inclinada/rotacionada.
        # O OK forte deve considerar principalmente forma normalizada, área e medidas rotacionadas.
        # Proteção principal para o gabarito com 2 referências:
        # se a peça bate muito bem com uma das referências em forma/área/Hu
        # e as medidas rotacionadas estão praticamente iguais, ela NÃO deve
        # reprovar por diferença pequena do skeleton/fio causada por brilho.
        excellent_reference_match = (
            shape_similarity >= 0.94
            and area_similarity >= 0.96
            and hu_similarity >= 0.94
            and confidence_score >= 0.86
            and float(model_rect_long_diff_ratio) <= 0.035
            and float(model_rect_short_diff_ratio) <= 0.060
            and float(model_area_diff_ratio) <= 0.070
        )

        # Corte/ponta/dimensão não pode depender só de "menor".
        # Em alguns casos, a peça cortada pode ficar com forma geral boa, mas
        # o comprimento do fio em pixels ficou muito diferente do gabarito.
        # Por isso agora existe uma trava ABSOLUTA de comprimento do fio:
        # se o fio medido fugir muito do gabarito, reprova mesmo quando área/forma
        # ainda parecem boas. Isso pega ponta cortada, ponta maior/menor e peça deformada.
        # O fio/skeleton não é mais critério de aprovação/reprovação.
        # Ele varia muito com reflexo, foco e posição da haste fina.
        # Mantemos as variáveis zeradas para preservar compatibilidade com o
        # restante do código/evidência, mas sem permitir NG por skeleton.
        # Guarda os valores reais do fio/skeleton antes de neutralizar a decisão por skeleton.
        # Eles NÃO reprovam sozinhos, mas ajudam a confirmar corte pequeno quando também
        # existe queda de forma e diferença na largura rotacionada.
        original_wire_diff_ratio = float(model_wire_length_diff_ratio)
        original_wire_short_ratio = float(model_wire_length_short_ratio)
        original_wire_abs_diff_ratio = abs(float(model_wire_length_diff_ratio))
        original_endpoint_diff = float(endpoint_diff)

        wire_abs_diff_ratio = 0.0
        model_wire_length_diff_ratio = 0.0
        model_wire_length_short_ratio = 0.0
        raw_skeleton_diff_ratio = 0.0
        endpoint_diff = 0.0

        # Quando a comparação normalizada fica praticamente perfeita, variações
        # do bbox comum e pequenas oscilações do skeleton não devem derrubar a
        # peça boa. Isso mantém o sistema tolerante à posição/rotação, sem liberar
        # corte real forte.
        very_strong_reference_match = (
            shape_similarity >= 0.96
            and area_similarity >= 0.965
            and hu_similarity >= 0.96
            and confidence_score >= 0.88
            and float(model_rect_long_diff_ratio) <= 0.040
            and float(model_rect_short_diff_ratio) <= 0.070
            and float(model_area_diff_ratio) <= 0.080
        )

        # Nova regra do gabarito com duas referências:
        # Depois que a peça é alinhada/normalizada, as medidas confiáveis para
        # comparar contra o gabarito são:
        # - rect_long: comprimento maior do retângulo rotacionado da peça;
        # - rect_short: largura/espessura visual do retângulo rotacionado;
        # - wire_length: comprimento aproximado do fio pelo skeleton;
        # - area/perímetro da máscara.
        #
        # Não usamos largura/altura do bounding box comum da tela como bloqueio,
        # porque ela muda quando a peça gira. O que reprova é medida rotacionada
        # fora do padrão salvo no gabarito.
        gabarito_dimension_failure = (
            not very_strong_reference_match
            and (
                # Ponta menor ou maior: skeleton foge do gabarito.
                (model_wire_length_short_ratio > 0.045 and wire_abs_diff_ratio > 0.045)
                or (model_wire_length_short_ratio < -0.060 and wire_abs_diff_ratio > 0.060)

                # Comprimento rotacionado fora do padrão. Esse é o "tamanho"
                # mais estável quando a peça está inclinada.
                or (
                    model_rect_long_diff_ratio > 0.075
                    and (
                        wire_abs_diff_ratio > 0.035
                        or shape_similarity < 0.96
                        or area_similarity < 0.97
                    )
                )

                # Largura/espessura rotacionada muito diferente também indica
                # objeto errado, corte, deformação ou segmentação incompleta.
                or (
                    model_rect_short_diff_ratio > 0.28
                    and (
                        shape_similarity < 0.96
                        or area_similarity < 0.94
                        or confidence_score < 0.88
                    )
                )

                # Área fora do gabarito junto com diferença de fio/forma.
                or (
                    model_area_diff_ratio > 0.14
                    and (
                        wire_abs_diff_ratio > 0.035
                        or shape_similarity < 0.94
                        or confidence_score < 0.84
                    )
                )
            )
        )

        # Se o gabarito foi feito com 2 referências e a peça atual bate muito
        # bem com uma delas, pequenas variações de fio/skeleton NÃO podem gerar NG.
        # O skeleton muda facilmente com brilho na haste fina; por isso usamos
        # como trava de segurança o conjunto: forma + Hu + área + medidas
        # rotacionadas. No seu teste ID de teste, o comp/larg rot estava ~1.0%/0.1%
        # e a peça não deveria reprovar por "ponta_cortada_forte".
        # Match seguro do gabarito:
        # Para fábrica bem iluminada, o skeleton/fio pode variar bastante por
        # reflexo na haste fina. Por isso, a peça boa do próprio gabarito deve
        # ser liberada quando as medidas reais rotacionadas batem com o gabarito,
        # mesmo que raw_width/raw_aspect/skeleton oscilem.
        # Match dimensional seguro:
        # Em alguns modelos, Hu/confiança podem cair por causa
        # da segmentação/reflexo, mesmo quando a peça é exatamente a mesma do
        # gabarito. Nesse caso, a assinatura dimensional deve prevalecer:
        # comprimento rotacionado, largura rotacionada, área, perímetro e forma.
        dimension_signature_match = (
            # Assinatura dimensional para produção automática:
            # A peça pode entrar na ROI em ângulo/posição diferente e a IoU/forma
            # normalizada pode cair. Se as medidas reais do gabarito batem,
            # a peça do próprio gabarito deve ser OK.
            shape_similarity >= 0.82
            and area_similarity >= 0.940
            and hu_similarity >= 0.900
            and confidence_score >= 0.800
            and float(model_rect_long_diff_ratio) <= 0.025
            and float(model_rect_short_diff_ratio) <= 0.065
            and float(model_area_diff_ratio) <= 0.065
            and float(model_perimeter_diff_ratio) <= 0.050
        )

        # Match dimensional global:
        # Esta é a regra principal para evitar falso NG em QUALQUER modelo.
        #
        # O problema real observado em fábrica é:
        # - reflexo/iluminação altera skeleton/fio/endpoints;
        # - Hu/confiança também podem cair em alguns ângulos;
        # - mas a peça correta mantém as medidas físicas reais:
        #   comprimento rotacionado, largura rotacionada, área e perímetro.
        #
        # Então a regra global é:
        # Se a assinatura dimensional do gabarito bate, skeleton/fio/endpoints
        # NÃO podem reprovar sozinhos. Eles viram alerta, não decisão de NG.
        dimension_signature_match = (
            shape_similarity >= 0.82
            and area_similarity >= 0.900
            and float(model_rect_long_diff_ratio) <= 0.030
            and float(model_rect_short_diff_ratio) <= 0.075
            and float(model_area_diff_ratio) <= 0.080
            and float(model_perimeter_diff_ratio) <= 0.065
        )

        # Assinatura dimensional muito forte:
        # usada para liberar peça do próprio gabarito mesmo quando Hu/confiança
        # sofrem com reflexo, desde que as medidas físicas estejam excelentes.
        strong_dimension_signature_match = (
            shape_similarity >= 0.86
            and area_similarity >= 0.930
            and float(model_rect_long_diff_ratio) <= 0.022
            and float(model_rect_short_diff_ratio) <= 0.060
            and float(model_area_diff_ratio) <= 0.060
            and float(model_perimeter_diff_ratio) <= 0.050
        )

        size_signature_match = (
            shape_similarity >= 0.800
            and area_similarity >= 0.930
            and float(model_rect_long_diff_ratio) <= 0.025
            and float(model_rect_short_diff_ratio) <= 0.080
            and float(model_area_diff_ratio) <= 0.065
            and float(model_perimeter_diff_ratio) <= 0.090
        )

        # Régua real do espaço ocupado pelo capilar:
        # agora que o skeleton saiu da decisão, a ponta cortada precisa ser pega
        # pela medida física que o ROI identifica: comprimento rotacionado.
        #
        # Positivo em model_rect_long_short_ratio = peça atual MENOR que o gabarito.
        # Exemplo genérico:
        # peça conforme: comprimento atual igual ou maior que o gabarito dentro da tolerância.
        # peça cortada: comprimento atual menor que o gabarito acima da tolerância.
        tip_space_short_failure = (
            float(model_rect_long_short_ratio) > 0.045
            and float(model_rect_long_diff_ratio) > 0.045
            and (
                shape_similarity < 0.82
                or area_similarity < 0.92
                or float(model_area_short_ratio) > 0.035
                or float(model_perimeter_short_ratio) > 0.035
                or float(model_rect_short_diff_ratio) > 0.055
            )
        )

        # Trava física genérica para peça excessivamente fechada.
        # Os limites são calculados a partir das referências do PRÓPRIO modelo,
        # portanto funcionam para modelos atuais e também para modelos futuros.
        # Quanto maior a variação natural entre referências, maior a tolerância.
        ref_count_for_opening = int(model_stats.get("ref_count", 0) or 0)
        rect_short_mad_ratio = float(model_stats.get("rect_short_mad_ratio", 0.0) or 0.0)
        opening_gap_mad_ratio = float(model_stats.get("opening_gap_mad_ratio", 0.0) or 0.0)

        # Base industrial para modelo com uma única referência; com duas ou mais,
        # adiciona 3x a dispersão robusta observada no cadastro.
        rect_short_close_limit = max(0.065, min(0.18, 0.045 + 3.0 * rect_short_mad_ratio))
        opening_gap_close_limit = max(0.080, min(0.22, 0.055 + 3.0 * opening_gap_mad_ratio))

        # Permite calibração opcional por modelo sem hardcode no Python.
        try:
            geometry_cfg = self._load_inspection_settings().get("geometry_tolerances_by_model", {})
            model_geometry_cfg = geometry_cfg.get(str(model_name or "").strip(), {}) if isinstance(geometry_cfg, dict) else {}
            if isinstance(model_geometry_cfg, dict):
                rect_short_close_limit = float(model_geometry_cfg.get("rect_short_close_limit", rect_short_close_limit))
                opening_gap_close_limit = float(model_geometry_cfg.get("opening_gap_close_limit", opening_gap_close_limit))
        except Exception:
            pass

        rect_short_close_limit = max(0.03, min(0.30, rect_short_close_limit))
        opening_gap_close_limit = max(0.04, min(0.35, opening_gap_close_limit))

        opening_metric_valid = (
            model_opening_gap > 0
            and current_opening_gap > 0
            and int(cur_opening_metrics.get("valid_columns", 0) or 0) >= 3
        )
        opening_gap_closed = (
            opening_metric_valid
            and opening_gap_short_ratio > opening_gap_close_limit
        )
        rect_short_closed = (
            float(model_rect_short_short_ratio) > rect_short_close_limit
            and float(model_rect_short_diff_ratio) > rect_short_close_limit
        )
        closed_geometry_failure = (
            rect_short_closed
            and (
                opening_gap_closed
                or shape_similarity < 0.86
                or outline_similarity < 0.82
            )
        )

        if closed_geometry_failure:
            reasons.append(
                "abertura_interna_menor_que_gabarito:"
                f"larg_rot_menor{model_rect_short_short_ratio:.3f}_"
                f"larg_rot_diff{model_rect_short_diff_ratio:.3f}_"
                f"gap_menor{opening_gap_short_ratio:.3f}_"
                f"gap_ref{model_opening_gap:.1f}_gap_atual{current_opening_gap:.1f}_"
                f"lim_larg{rect_short_close_limit:.3f}_lim_gap{opening_gap_close_limit:.3f}_"
                f"refs{ref_count_for_opening}_forma{shape_similarity:.2f}"
            )

        reference_safe_match = (
            not tip_space_short_failure
            and not closed_geometry_failure
            and (
                excellent_reference_match
            or very_strong_reference_match
            or strong_dimension_signature_match
            or dimension_signature_match
            or size_signature_match
            or dimension_signature_match
            or (
                # Caso produção/gabarito 2 referências:
                # mesma peça em outra posição, com forma/área normalizada boas.
                shape_similarity >= 0.90
                and area_similarity >= 0.970
                and hu_similarity >= 0.970
                and confidence_score >= 0.88
                and float(model_rect_long_diff_ratio) <= 0.030
                and float(model_rect_short_diff_ratio) <= 0.040
                and float(model_area_diff_ratio) <= 0.050
                and float(model_perimeter_diff_ratio) <= 0.050
            )
            or (
                # Caso com variação de reflexo:
        # área normalizada pode cair, mas as medidas reais do gabarito ficam dentro do padrão.
                shape_similarity >= 0.880
                and hu_similarity >= 0.970
                and confidence_score >= 0.880
                and float(model_rect_long_diff_ratio) <= 0.018
                and float(model_rect_short_diff_ratio) <= 0.025
                and float(model_area_diff_ratio) <= 0.055
                and float(model_perimeter_diff_ratio) <= 0.025
            )
            )
        )

        if reference_safe_match:
            # Remove suspeitas fracas criadas por reflexo/skeleton/endpoints.
            # Mantém a reprovação apenas quando medidas físicas reais fogem do
            # gabarito em conjunto: comprimento/largura rotacionados, área,
            # perímetro ou forma muito baixa.
            false_ng_prefixes = (
                "comprimento_do_fio_menor_que_gabarito",
                "comprimento_do_fio_em_pixel_fora_do_gabarito",
                "comprimento_diferente",
                "ponta_cortada_forte",
                "ponta_cortada_comprimento_menor",
                "pontas_diferentes_ou_corte",
                "pontas_diferentes",
                "largura_proporcao_e_comprimento_diferentes",
                "proporcao_e_comprimento_diferentes",
                "comprimento_rotacionado_menor",
                "comprimento_menor_que_gabarito",
                "peca_cortada_ou_comprimento_diferente",
                "ponta_cortada_comprimento_menor",
            )

            cut_failures = [
                cf for cf in cut_failures
                if not any(str(cf).startswith(prefix) for prefix in false_ng_prefixes)
            ]
            reasons = [
                r for r in reasons
                if not any(str(r).startswith(prefix) for prefix in false_ng_prefixes)
            ]
            gabarito_dimension_failure = False

        # Confirmação física real de defeito:
        # Conta quantas medidas estáveis realmente fugiram do gabarito.
        # Skeleton/fio e endpoints NÃO entram aqui, pois os testes mostraram que
        # variam com reflexo/posição em ambiente de fábrica.
        physical_defect_votes = 0
        if float(model_rect_long_diff_ratio) > 0.060:
            physical_defect_votes += 1
        if float(model_rect_short_diff_ratio) > 0.120:
            physical_defect_votes += 1
        if float(model_area_diff_ratio) > 0.110:
            physical_defect_votes += 1
        if float(model_perimeter_diff_ratio) > 0.090:
            physical_defect_votes += 1
        if shape_similarity < 0.780:
            physical_defect_votes += 1

        physical_defect_confirmed = (
            physical_defect_votes >= 2
            or (
                float(model_rect_long_diff_ratio) > 0.085
                and (
                    float(model_area_diff_ratio) > 0.060
                    or float(model_perimeter_diff_ratio) > 0.060
                    or shape_similarity < 0.840
                )
            )
            or tip_space_short_failure
            or closed_geometry_failure
        )

        if tip_space_short_failure:
            decision_failures.append(
                "espaco_do_capilar_menor_que_gabarito:"
                f"comp_menor{model_rect_long_short_ratio:.2f}_"
                f"comp_diff{model_rect_long_diff_ratio:.2f}_"
                f"larg_diff{model_rect_short_diff_ratio:.2f}_"
                f"area_menor{model_area_short_ratio:.2f}_"
                f"forma{shape_similarity:.2f}"
            )
            if "espaco_do_capilar_menor_que_gabarito" not in reasons:
                reasons.append("espaco_do_capilar_menor_que_gabarito")

        # Regra industrial de ponta/extremidade:
        # ponta menor, ponta maior ou corte pequeno não podem depender só de IoU/Hu,
        # porque a forma geral pode continuar parecida. Se a medida do fio fugir
        # do gabarito e não for uma referência praticamente idêntica, reprova.
        strict_short_tip_failure = False
        strict_long_tip_failure = False
        strict_rect_length_failure = (
            abs(float(model_rect_long_diff_ratio)) > 0.080
            and abs(float(model_rect_long_short_ratio)) > 0.080
            and not reference_safe_match
            and (shape_similarity < 0.92 or confidence_score < 0.86)
        )
        strict_wire_extreme_failure = False
        # Regra refinada após teste real ID de teste x ID de teste:
        # - ID de teste bom tinha diferença de fio baixa (~3.5%).
        # - ID de teste cortado passou com diferença moderada (~12.3%), mas a forma caiu (~70%).
        # - ID de teste cortado passou com diferença menor (~6.7%), mas ainda mostrou queda
        #   de forma/área/compatibilidade. Para esse tipo de defeito pequeno, a regra
        #   precisa olhar o sentido da medida: atual MENOR que o gabarito.
        # Portanto, corte/ponta menor reprova em três cenários:
        #   1) diferença forte de fio acima de 15%;
        #   2) diferença moderada acima de 10% junto com queda de forma/confiança;
        #   3) diferença menor acima de 5.5% quando a peça está MENOR que o gabarito
        #      e a forma/área/Hu também mostram perda de compatibilidade.
        moderate_short_tip_failure = False

        length_abs_diff_failure = (
            physical_defect_confirmed
            and not reference_safe_match
            and (
                gabarito_dimension_failure
                or strict_wire_extreme_failure
                or strict_short_tip_failure
                or strict_long_tip_failure
                or strict_rect_length_failure
                or moderate_short_tip_failure
            )
        )

        if gabarito_dimension_failure and "medidas_do_gabarito_fora_do_padrao" not in reasons:
            reasons.append(
                "medidas_do_gabarito_fora_do_padrao:"
                f"rect{model_rect_long_diff_ratio:.2f}_larg{model_rect_short_diff_ratio:.2f}_"
                f"fio{wire_abs_diff_ratio:.2f}_area{model_area_diff_ratio:.2f}"
            )

        # Corte extremo ainda reprova, mas corte moderado só reprova quando a
        # forma/confianca também indicarem divergência.
        very_strong_cut_failure = (
            length_abs_diff_failure
            or (model_wire_length_short_ratio > 0.18 and shape_similarity < 0.94)
            or (model_rect_long_short_ratio > 0.18 and shape_similarity < 0.94)
            or (model_long_side_short_ratio > 0.18 and shape_similarity < 0.94)
            or (model_perimeter_short_ratio > 0.18 and shape_similarity < 0.94)
        )

        strong_cut_failure = (
            physical_defect_confirmed
            and not reference_safe_match
            and (
                length_abs_diff_failure
                or (
                    not excellent_reference_match
                    and (
                        very_strong_cut_failure
                        or model_rect_long_short_ratio > 0.14
                        or model_long_side_short_ratio > 0.14
                        or (
                            model_perimeter_short_ratio > 0.12
                            and model_rect_long_short_ratio > 0.06
                        )
                    )
                )
            )
        )

        if length_abs_diff_failure:
            if gabarito_dimension_failure:
                motivo_len = "medidas_do_gabarito_fora_do_padrao"
            elif strict_short_tip_failure:
                motivo_len = "ponta_menor_que_gabarito"
            elif strict_long_tip_failure:
                motivo_len = "ponta_maior_que_gabarito"
            elif strict_rect_length_failure:
                motivo_len = "comprimento_rotacionado_fora_do_gabarito"
            elif moderate_short_tip_failure:
                motivo_len = "ponta_maior_menor_que_gabarito"
            else:
                motivo_len = "comprimento_do_fio_em_pixel_fora_do_gabarito"
            if motivo_len not in reasons:
                reasons.append(motivo_len)

        combined_cut_failure = (
            not reference_safe_match
            and not excellent_reference_match
            and bool(cut_failures)
            and (
                (shape_similarity < 0.72 or confidence_score < 0.66)
                and (
                    model_wire_length_short_ratio > 0.055
                    or model_perimeter_short_ratio > 0.08
                    or model_rect_long_short_ratio > 0.08
                    or model_long_side_short_ratio > 0.08
                )
            )
        )

        if strong_cut_failure and not reference_safe_match:
            if length_abs_diff_failure:
                if gabarito_dimension_failure:
                    decision_failures.append(
                        "medidas_do_gabarito_fora_do_padrao:"
                        f"rect{model_rect_long_diff_ratio:.2f}_larg{model_rect_short_diff_ratio:.2f}_"
                        f"fio{wire_abs_diff_ratio:.2f}_area{model_area_diff_ratio:.2f}_forma{shape_similarity:.2f}"
                    )
                elif strict_short_tip_failure:
                    decision_failures.append(
                        "ponta_menor_que_gabarito:"
                        f"fio_menor{model_wire_length_short_ratio:.2f}_diff{wire_abs_diff_ratio:.2f}_"
                        f"forma{shape_similarity:.2f}_area{area_similarity:.2f}_hu{hu_similarity:.2f}"
                    )
                elif strict_long_tip_failure:
                    decision_failures.append(
                        "ponta_maior_que_gabarito:"
                        f"fio_maior{abs(model_wire_length_short_ratio):.2f}_diff{wire_abs_diff_ratio:.2f}_"
                        f"forma{shape_similarity:.2f}_area{area_similarity:.2f}_hu{hu_similarity:.2f}"
                    )
                elif strict_rect_length_failure:
                    decision_failures.append(
                        "comprimento_rotacionado_fora_do_gabarito:"
                        f"rect{model_rect_long_diff_ratio:.2f}_fio{wire_abs_diff_ratio:.2f}_forma{shape_similarity:.2f}"
                    )
                elif moderate_short_tip_failure:
                    decision_failures.append(
                        "ponta_maior_menor_que_gabarito:"
                        f"fio_menor{model_wire_length_short_ratio:.2f}_diff{wire_abs_diff_ratio:.2f}_"
                        f"forma{shape_similarity:.2f}_area{area_similarity:.2f}_hu{hu_similarity:.2f}"
                    )
                else:
                    decision_failures.append(
                        "ponta_maior_menor_ou_fio_diferente_do_gabarito:"
                        f"fio_diff{wire_abs_diff_ratio:.2f}_forma{shape_similarity:.2f}_hu{hu_similarity:.2f}"
                    )
            else:
                decision_failures.append(
                    "peca_cortada_ou_menor_que_gabarito:"
                    f"fio{model_wire_length_short_ratio:.2f}_per{model_perimeter_short_ratio:.2f}_"
                    f"long{model_long_side_short_ratio:.2f}_rect{model_rect_long_short_ratio:.2f}"
                )
        elif combined_cut_failure:
            decision_failures.append(
                "suspeita_confirmada_de_corte_ou_deformacao:"
                f"forma{shape_similarity:.2f}_conf{confidence_score:.2f}"
            )
        elif cut_failures:
            reasons.append(
                "ALERTA: suspeita de corte ignorada porque forma, area e confianca ficaram dentro do gabarito"
            )

        if len(real_size_failures) >= 3 and confidence_score < 0.68:
            decision_failures.append(f"medidas_reais_diferentes:{len(real_size_failures)}")

        # 2) Peça torta/dobrada: mesmo que área/perímetro sejam parecidos,
        # a forma contra o gabarito cai. Este é o caso que você marcou em vermelho.
        if shape_similarity < 0.65 and confidence_score < 0.70:
            decision_failures.append(
                f"trecho_torto_ou_fora_do_gabarito:forma{shape_similarity:.2f}_conf{confidence_score:.2f}"
            )

        if shape_similarity < 0.60:
            decision_failures.append(f"forma_muito_diferente:{shape_similarity:.2f}")

        # 3) Área muito diferente também indica peça cortada, incompleta ou outro modelo.
        if area_similarity < 0.86:
            decision_failures.append(f"area_fora_do_gabarito:{area_similarity:.2f}")

        # 4) Se Hu estiver muito ruim E a forma não estiver excelente, reprova.
        # Se a forma/área estiverem boas, Hu não reprova sozinho.
        if hu_similarity < 0.45 and shape_similarity < 0.70:
            decision_failures.append(f"compatibilidade_hu_baixa:{hu_similarity:.2f}")

        # 5) Baixa confiança geral só reprova quando a forma também não está claramente boa.
        # Isso evita reprovar uma peça boa só por variação de Hu.
        if confidence_score < 0.58 and shape_similarity < 0.70:
            decision_failures.append(f"confidence_baixa:{confidence_score:.2f}")

        # 6) Recuperação controlada: peça com forma e área boas aprova mesmo se Hu variar.
        # Exemplo: mesma peça girada/espelhada pode ter Hu baixo, mas forma/área altas.
        strong_shape_ok = shape_similarity >= 0.70 and area_similarity >= 0.88
        balanced_ok = shape_similarity >= 0.66 and area_similarity >= 0.90 and confidence_score >= 0.62

        # OK por equivalência de orientação:
        # quando é a mesma peça girada, a IoU pode cair porque o recorte/máscara muda,
        # mas área, Hu e confiança continuam altos. Nesse caso largura/altura do bbox
        # NÃO podem reprovar nem virar motivo principal.
        orientation_equivalent_ok = (
            shape_similarity >= 0.55
            and area_similarity >= 0.94
            and hu_similarity >= 0.70
            and confidence_score >= 0.70
            and not strong_cut_failure
            and not combined_cut_failure
        )

        if decision_failures and not ((strong_shape_ok or orientation_equivalent_ok) and not (strong_cut_failure or combined_cut_failure)):
            approved = False
            reasons.extend(decision_failures)
        elif decision_failures and (strong_shape_ok or orientation_equivalent_ok) and not (strong_cut_failure or combined_cut_failure):
            approved = True
            reasons.append(
                f"aprovado_por_forma_area:forma{shape_similarity:.2f}_area{area_similarity:.2f}_hu{hu_similarity:.2f}"
            )
        elif not (strong_shape_ok or balanced_ok or orientation_equivalent_ok):
            approved = False
            reasons.append(
                f"criterios_insuficientes:forma{shape_similarity:.2f}_area{area_similarity:.2f}_conf{confidence_score:.2f}"
            )
        else:
            approved = True
            if excellent_reference_match:
                reasons.append(
                    f"referencia_especifica_ok:forma{shape_similarity:.2f}_area{area_similarity:.2f}_conf{confidence_score:.2f}"
                )
            if orientation_equivalent_ok and not (strong_shape_ok or balanced_ok):
                reasons.append(
                    f"orientacao_equivalente_ok:forma{shape_similarity:.2f}_area{area_similarity:.2f}_hu{hu_similarity:.2f}_conf{confidence_score:.2f}"
                )
            reasons.append("criterios_sem_skeleton_ok")

        # Liberação final para a peça do próprio gabarito:
        # Se o match seguro está ativo, qualquer reprovação causada apenas por
        # bbox comum/skeleton/reflexo deve ser convertida para OK. Peça cortada
        # real continua sendo pega quando comprimento/largura rotacionados,
        # área ou perímetro saírem do padrão.
        if reference_safe_match:
            approved = True
            decision_failures = []
            reasons = [
                r for r in reasons
                if not (
                    str(r).startswith("largura_proporcao_e_comprimento_diferentes")
                    or str(r).startswith("proporcao_e_comprimento_diferentes")
                    or str(r).startswith("comprimento_diferente")
                    or str(r).startswith("comprimento_do_fio_menor_que_gabarito")
                    or str(r).startswith("comprimento_do_fio_em_pixel_fora_do_gabarito")
                    or str(r).startswith("ponta_cortada_forte")
                    or str(r).startswith("ponta_cortada_comprimento_menor")
                    or str(r).startswith("pontas_diferentes_ou_corte")
                    or str(r).startswith("peca_cortada_ou_comprimento_diferente")
                )
            ]
            if dimension_signature_match and "gabarito_2refs_match_dimensional" not in reasons:
                reasons.append("gabarito_2refs_match_dimensional")
            elif "gabarito_2refs_match_seguro" not in reasons:
                reasons.append("gabarito_2refs_match_seguro")

        # Liberação final global anti-falso-NG:
        # Se a assinatura dimensional do gabarito bate, a peça é considerada OK,
        # independentemente de variações do skeleton/fio/endpoints causadas por
        # reflexo. Isso vale para qualquer modelo cadastrado.
        if reference_safe_match and not physical_defect_confirmed:
            approved = True
            decision_failures = []
            false_ng_prefixes_final = (
                "largura_proporcao_e_comprimento_diferentes",
                "proporcao_e_comprimento_diferentes",
                "comprimento_diferente",
                "comprimento_do_fio_menor_que_gabarito",
                "comprimento_do_fio_em_pixel_fora_do_gabarito",
                "ponta_cortada_forte",
                "ponta_cortada_comprimento_menor",
                "pontas_diferentes_ou_corte",
                "pontas_diferentes",
                "peca_cortada_ou_comprimento_diferente",
                "ponta_menor_que_gabarito",
                "ponta_maior_que_gabarito",
            )
            reasons = [
                r for r in reasons
                if not any(str(r).startswith(prefix) for prefix in false_ng_prefixes_final)
            ]
            if strong_dimension_signature_match and "gabarito_match_dimensional_forte" not in reasons:
                reasons.append("gabarito_match_dimensional_forte")
            elif size_signature_match and "gabarito_match_tamanho_real" not in reasons:
                reasons.append("gabarito_match_tamanho_real")
            elif "gabarito_match_dimensional_seguro" not in reasons:
                reasons.append("gabarito_match_dimensional_seguro")

        skeleton_disabled_prefixes = (
            "comprimento_do_fio_menor_que_gabarito",
            "comprimento_do_fio_em_pixel_fora_do_gabarito",
            "comprimento_diferente",
            "ponta_cortada_forte",
            "ponta_cortada_comprimento_menor",
            "pontas_diferentes_ou_corte",
            "pontas_diferentes",
            "ponta_menor_que_gabarito",
            "ponta_maior_que_gabarito",
            "peca_cortada_ou_comprimento_diferente",
        )
        cut_failures = [
            cf for cf in cut_failures
            if not any(str(cf).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]
        reasons = [
            r for r in reasons
            if not any(str(r).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]
        decision_failures = [
            df for df in decision_failures
            if not any(str(df).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]

        # Limpeza final: skeleton/fio/endpoints não podem decidir NG.
        cut_failures = [
            cf for cf in cut_failures
            if not any(str(cf).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]
        reasons = [
            r for r in reasons
            if not any(str(r).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]
        decision_failures = [
            df for df in decision_failures
            if not any(str(df).startswith(prefix) for prefix in skeleton_disabled_prefixes)
        ]

        # Trava final global de corte por espaço real do ROI:
        # Skeleton/fio não decide NG. A peça cortada é detectada pelo comprimento
        # rotacionado menor que o gabarito, com apoio de largura, forma, área ou perímetro.
        final_tip_space_short_failure = (
            float(model_rect_long_short_ratio) >= 0.040
            and float(model_rect_long_diff_ratio) >= 0.040
            and (
                float(model_rect_short_diff_ratio) >= 0.055
                or shape_similarity < 0.830
                or float(model_area_short_ratio) >= 0.025
                or float(model_perimeter_short_ratio) >= 0.025
            )
        )

        if final_tip_space_short_failure:
            approved = False
            failure_reason = (
                "espaco_do_capilar_menor_que_gabarito:"
                f"comp_menor{model_rect_long_short_ratio:.2f}_"
                f"comp_diff{model_rect_long_diff_ratio:.2f}_"
                f"larg_diff{model_rect_short_diff_ratio:.2f}_"
                f"area_menor{model_area_short_ratio:.2f}_"
                f"per_menor{model_perimeter_short_ratio:.2f}_"
                f"forma{shape_similarity:.2f}"
            )
            if failure_reason not in decision_failures:
                decision_failures.append(failure_reason)

            ok_prefixes = (
                "criterios_sem_skeleton_ok",
                "criterios_combinados_ok",
                "espaco_do_capilar_menor_que_gabarito",
            "gabarito_match_dimensional_forte",
                "gabarito_match_tamanho_real",
                "gabarito_match_dimensional_seguro",
                "gabarito_2refs_match_dimensional",
                "gabarito_2refs_match_seguro",
                "referencia_especifica_ok",
                "orientacao_equivalente_ok",
                "aprovado_por_forma_area",
            )
            reasons = [
                r for r in reasons
                if not any(str(r).startswith(prefix) for prefix in ok_prefixes)
            ]
            if "espaco_do_capilar_menor_que_gabarito" not in reasons:
                reasons.append("espaco_do_capilar_menor_que_gabarito")

        # Trava refinada para ponta cortada pequena.
        # O teste ID 19 mostrou que uma ponta cortada pode manter área, perímetro
        # e comprimento rotacionado muito próximos do gabarito. Nessa situação,
        # o sinal aparece como conjunto: forma um pouco menor, largura rotacionada
        # alterada e fio/skeleton com diferença moderada.
        # O fio continua NÃO reprovando sozinho; ele só confirma o NG junto com
        # forma + largura rotacionada.
        localized_tip_cut_confirmed = (
            not final_tip_space_short_failure
            and float(localized_tip_short_ratio) >= 0.125
            and shape_similarity >= 0.720
            and area_similarity >= 0.850
            and confidence_score >= 0.700
            and float(model_rect_long_diff_ratio) <= 0.085
        )

        # Caso ID 26 observado em teste real:
        # A ponta superior foi cortada, mas área/perímetro/IoU continuaram bons
        # porque a segmentação ainda pegou quase todo o corpo circular.
        # O sinal desse defeito foi uma assinatura bem específica:
        # - forma moderada (~80%);
        # - área normalizada quase perfeita;
        # - diferença real de área do gabarito acima de 5%;
        # - comprimento/largura rotacionados com pequena divergência;
        # - perímetro e fio praticamente iguais.
        # Isso indica que o corpo é parecido, mas uma extremidade local mudou.
        subtle_top_tip_cut_signature = (
            shape_similarity <= 0.835
            and area_similarity >= 0.985
            and 0.780 <= confidence_score <= 0.860
            and float(model_area_diff_ratio) >= 0.055
            and float(model_area_diff_ratio) <= 0.095
            and float(model_perimeter_diff_ratio) <= 0.025
            and float(model_rect_long_diff_ratio) >= 0.020
            and float(model_rect_long_diff_ratio) <= 0.045
            and float(model_rect_short_diff_ratio) >= 0.030
            and float(model_rect_short_diff_ratio) <= 0.065
            and float(original_wire_abs_diff_ratio) <= 0.025
        )

        # Assinatura universal de ponta maior/menor contra o gabarito.
        #
        # Este é o ajuste para o caso real ID 46 x ID 47:
        # a peça pode manter área/perímetro/retângulo rotacionado bem próximos,
        # mas a quantidade/forma das extremidades muda quando uma ponta foi
        # cortada ou ficou menor.
        #
        # Não usamos endpoint/pontas sozinho, porque reflexo pode alterar esse
        # número. Ele só reprova quando vem junto com queda de forma ou
        # diferença localizada na ponta, sempre comparando contra as imagens do
        # gabarito do modelo atual. Assim a regra vale para qualquer modelo
        # cadastrado, mesmo com formato diferente.
        endpoint_tip_mismatch_signature = (
            float(original_endpoint_diff) >= 8.0
            and shape_similarity <= 0.875
            and area_similarity >= 0.900
            and confidence_score >= 0.720
            and float(model_area_diff_ratio) <= 0.120
            and float(model_perimeter_diff_ratio) <= 0.065
            and (
                float(model_rect_long_diff_ratio) >= 0.018
                or float(model_rect_short_diff_ratio) >= 0.018
                or float(localized_tip_short_ratio) >= 0.055
            )
        )

        # Trava específica para uma única ponta menor:
        # Mesmo com 90%+ de forma e medidas globais excelentes, uma extremidade
        # encurtada deve reprovar. A confirmação vem da comparação localizada
        # contra a referência já normalizada, não de posição/rotação.
        single_tip_short_confirmed = (
            not final_tip_space_short_failure
            and float(paired_tip_short_ratio) >= 0.080
            and shape_similarity >= 0.80
            and area_similarity >= 0.88
            and float(model_rect_long_diff_ratio) <= 0.070
            and float(model_perimeter_diff_ratio) <= 0.100
        )

        small_tip_cut_confirmed = (
            not final_tip_space_short_failure
            and (
                single_tip_short_confirmed
                or localized_tip_cut_confirmed
                or subtle_top_tip_cut_signature
                or endpoint_tip_mismatch_signature
                or (
                    shape_similarity <= 0.825
                    and area_similarity >= 0.945
                    and confidence_score <= 0.855
                    and float(model_rect_short_diff_ratio) >= 0.060
                    and float(original_wire_abs_diff_ratio) >= 0.038
                    and float(model_rect_long_diff_ratio) <= 0.035
                )
            )
        )

        if small_tip_cut_confirmed:
            approved = False
            failure_reason = (
                "ponta_cortada_pequena_confirmada:"
                f"forma{shape_similarity:.2f}_"
                f"area{area_similarity:.2f}_"
                f"larg_rot{model_rect_short_diff_ratio:.2f}_"
                f"fio_diff{original_wire_abs_diff_ratio:.2f}_"
                f"ponta_local{localized_tip_short_ratio:.2f}_"
                f"ponta_par{paired_tip_short_ratio:.2f}_"
                f"ponta_unica{int(bool(single_tip_short_confirmed))}_"
                f"assinatura_topo{int(bool(subtle_top_tip_cut_signature))}_"
                f"pontas_diff{original_endpoint_diff:.0f}_"
                f"assinatura_pontas{int(bool(endpoint_tip_mismatch_signature))}_"
                f"conf{confidence_score:.2f}"
            )
            if failure_reason not in decision_failures:
                decision_failures.append(failure_reason)

            ok_prefixes = (
                "criterios_sem_skeleton_ok",
                "criterios_combinados_ok",
                "gabarito_match_dimensional_forte",
                "gabarito_match_tamanho_real",
                "gabarito_match_dimensional_seguro",
                "gabarito_2refs_match_dimensional",
                "gabarito_2refs_match_seguro",
                "referencia_especifica_ok",
                "orientacao_equivalente_ok",
                "aprovado_por_forma_area",
            )
            reasons = [
                r for r in reasons
                if not any(str(r).startswith(prefix) for prefix in ok_prefixes)
            ]
            if "ponta_cortada_pequena_confirmada" not in reasons:
                reasons.append("ponta_cortada_pequena_confirmada")

        # Normalização final da decisão para ambiente de esteira.
        # Evita que uma peça boa seja NG por Hu zerado, skeleton/fio instável,
        # perímetro isolado ou pequena variação de segmentação na ponta fina.
        stable_dimension_similarity = min(
            max(0.0, 1.0 - min(float(model_rect_long_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_rect_short_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_area_diff_ratio), 1.0)),
            max(0.0, 1.0 - min(float(model_perimeter_diff_ratio), 1.0)),
        )
        operational_confidence = (
            shape_similarity * 0.42
            + area_similarity * 0.30
            + stable_dimension_similarity * 0.20
            + hu_similarity * 0.08
        )
        confidence_score = float(max(0.0, min(1.0, operational_confidence)))

        # Aplica novamente o boost por contorno agora que a similaridade
        # dimensional está calculada. Isso é o que faz a peça rotacionada entrar
        # no range configurado pelo operador quando o contorno externo bate.
        if outline_orientation_match:
            contour_confidence = min(0.98, outline_similarity * 0.72 + stable_dimension_similarity * 0.18 + hu_similarity * 0.10)
            confidence_score = float(max(confidence_score, contour_confidence))
            shape_similarity = float(max(shape_similarity, outline_similarity))
            area_similarity = float(max(area_similarity, min(0.92, 0.62 + outline_similarity * 0.28)))
            score = confidence_score
        else:
            score = confidence_score

        # Confirma defeito físico quando pelo menos duas medidas independentes
        # ficam fora do gabarito. Skeleton/fio/Hu não entram nesta contagem.
        #
        # Isso impede dois erros opostos:
        # - falso NG por reflexo em uma única medida;
        # - falso OK quando forma, área e perímetro mostram uma peça diferente.
        physical_measure_failures: list[str] = []

        if shape_similarity < 0.78:
            physical_measure_failures.append(
                f"forma_fora_do_gabarito:{shape_similarity:.3f}"
            )
        if float(model_area_diff_ratio) > 0.10:
            physical_measure_failures.append(
                f"area_fora_do_gabarito:{model_area_diff_ratio:.3f}"
            )
        if float(model_perimeter_diff_ratio) > 0.18:
            physical_measure_failures.append(
                f"perimetro_fora_do_gabarito:{model_perimeter_diff_ratio:.3f}"
            )
        if float(model_rect_long_diff_ratio) > 0.10:
            physical_measure_failures.append(
                f"comprimento_rotacionado_fora:{model_rect_long_diff_ratio:.3f}"
            )
        if float(model_rect_short_diff_ratio) > 0.12:
            physical_measure_failures.append(
                f"largura_rotacionada_fora:{model_rect_short_diff_ratio:.3f}"
            )

        multiple_physical_measures_failed = len(physical_measure_failures) >= 2

        strong_physical_ng = (
            closed_geometry_failure
            or final_tip_space_short_failure
            or small_tip_cut_confirmed
            or multiple_physical_measures_failed
            or (
                shape_similarity < 0.62
                and area_similarity < 0.86
            )
            or (
                float(model_rect_long_diff_ratio) > 0.18
                and float(model_area_diff_ratio) > 0.16
                and shape_similarity < 0.82
            )
            or (
                float(model_rect_short_diff_ratio) > 0.32
                and shape_similarity < 0.78
            )
        )

        if multiple_physical_measures_failed:
            approved = False
            decision_failures.extend(
                failure
                for failure in physical_measure_failures
                if failure not in decision_failures
            )
            reasons = [
                reason
                for reason in reasons
                if not (
                    str(reason).startswith("gabarito_ok_estavel")
                    or str(reason).startswith("gabarito_match_")
                    or str(reason).startswith("criterios_sem_skeleton_ok")
                    or str(reason).startswith("criterios_combinados_ok")
                    or str(reason).startswith("referencia_especifica_ok")
                    or str(reason).startswith("orientacao_equivalente_ok")
                    or str(reason).startswith("aprovado_por_forma_area")
                )
            ]
            reasons.append(
                "medidas_fisicas_fora_do_gabarito:"
                + "|".join(physical_measure_failures)
            )

        stable_ok_signature = (
            not strong_physical_ng
            and not multiple_physical_measures_failed
            and shape_similarity >= 0.70
            and area_similarity >= 0.88
            and stable_dimension_similarity >= 0.78
            and confidence_score >= 0.62
        )

        if stable_ok_signature:
            approved = True
            decision_failures = []
            remove_prefixes = (
                "perimetro_menor_que_gabarito",
                "medidas_do_gabarito_fora_do_padrao",
                "CONFIANCA baixa",
                "compatibilidade_hu_baixa",
                "confidence_baixa",
                "criterios_insuficientes",
                "ALERTA: suspeita de corte",
            )
            reasons = [
                r for r in reasons
                if not any(str(r).startswith(prefix) for prefix in remove_prefixes)
            ]
            reasons.append(
                f"gabarito_ok_estavel:forma{shape_similarity:.2f}_area{area_similarity:.2f}_dim{stable_dimension_similarity:.2f}_conf{confidence_score:.2f}"
            )
        elif strong_physical_ng:
            approved = False
            reasons.append(
                f"ng_fisico_confirmado:forma{shape_similarity:.2f}_area{area_similarity:.2f}_dim{stable_dimension_similarity:.2f}_conf{confidence_score:.2f}"
            )

        # Regra final não sobrescrevível:
        # nenhuma recuperação por contorno, área ou confiança pode aprovar uma
        # peça cuja abertura/largura rotacionada ficou fisicamente menor.
        if closed_geometry_failure:
            approved = False
            decision_failures.append(
                "abertura_interna_fechada_confirmada:"
                f"limite{rect_short_close_limit:.3f}_"
                f"larg_rot_menor{model_rect_short_short_ratio:.3f}_"
                f"gap_menor{opening_gap_short_ratio:.3f}"
            )
            reasons = [
                r for r in reasons
                if not (
                    str(r).startswith("gabarito_ok_estavel")
                    or str(r).startswith("gabarito_match_")
                    or str(r).startswith("criterios_sem_skeleton_ok")
                    or str(r).startswith("criterios_combinados_ok")
                    or str(r).startswith("referencia_especifica_ok")
                    or str(r).startswith("orientacao_equivalente_ok")
                    or str(r).startswith("aprovado_por_forma_area")
                )
            ]
            if "abertura_interna_fechada_confirmada" not in reasons:
                reasons.append("abertura_interna_fechada_confirmada")

        # Trava final: duas ou mais medidas físicas fora do padrão não podem ser
        # recuperadas posteriormente por confiança, contorno ou regra anti-falso-NG.
        if multiple_physical_measures_failed:
            approved = False
            for failure in physical_measure_failures:
                if failure not in decision_failures:
                    decision_failures.append(failure)

        # Motivos explicativos para operador.
        # Estes motivos aparecem no painel lateral, na evidência e no payload da API.
        # A ideia é deixar claro POR QUE aprovou ou reprovou, sem depender só de códigos técnicos.
        min_shape_ok = 0.66
        min_area_ok = 0.88
        min_conf_ok = 0.62

        explanation_reasons: list[str] = []
        if approved:
            explanation_reasons.append(
                f"DECISAO: APROVADO por conjunto do gabarito | forma {shape_similarity * 100:.1f}% | "
                f"area {area_similarity * 100:.1f}% | confianca {confidence_score * 100:.1f}%"
            )
            explanation_reasons.append(
                "CRITERIO: largura isolada nao reprova; decisao usa forma + area + comprimento/perimetro + confianca geral"
            )
        else:
            explanation_reasons.append("DECISAO: REPROVADO por divergencia contra o gabarito")

            if shape_similarity < min_shape_ok:
                explanation_reasons.append(
                    f"FORMA abaixo do minimo: encontrado {shape_similarity * 100:.1f}% | minimo {min_shape_ok * 100:.1f}%"
                )
            else:
                explanation_reasons.append(
                    f"FORMA OK: encontrado {shape_similarity * 100:.1f}% | minimo {min_shape_ok * 100:.1f}%"
                )

            if area_similarity < min_area_ok:
                explanation_reasons.append(
                    f"AREA fora do gabarito: encontrado {area_similarity * 100:.1f}% | minimo {min_area_ok * 100:.1f}%"
                )
            else:
                explanation_reasons.append(
                    f"AREA OK: encontrado {area_similarity * 100:.1f}%"
                )

            if confidence_score < min_conf_ok:
                explanation_reasons.append(
                    f"CONFIANCA baixa: encontrado {confidence_score * 100:.1f}% | minimo {min_conf_ok * 100:.1f}%"
                )

            if raw_width_diff_ratio > 0.30 or raw_aspect_diff_ratio > 0.35:
                explanation_reasons.append(
                    f"DIMENSAO divergente: largura {raw_width_diff_ratio * 100:.1f}% | proporcao {raw_aspect_diff_ratio * 100:.1f}%"
                )

            if closed_geometry_failure:
                explanation_reasons.append(
                    "ABERTURA INTERNA: peça mais fechada que o gabarito "
                    f"(largura rotacionada menor {model_rect_short_short_ratio * 100:.1f}% | "
                    f"limite {rect_short_close_limit * 100:.1f}%)"
                )

            if strong_cut_failure:
                explanation_reasons.append("CORTE/PONTA/MEDIDA: corte ou medida menor confirmado contra o gabarito")
            elif combined_cut_failure:
                explanation_reasons.append("CORTE/PONTA/MEDIDA: suspeita confirmada por medida + forma/confianca baixa")
            elif cut_failures:
                explanation_reasons.append("CORTE/PONTA/MEDIDA: apenas alerta; nao reprovou sozinho")

        # Coloca os motivos humanos primeiro para a interface mostrar exatamente eles.
        reasons = explanation_reasons + reasons

        reasons.append(
            f"debug_score:{score:.2f};iou:{iou:.2f};hu:{hu_distance:.2f};"
            f"raw_area:{raw_area_diff_ratio:.2f};raw_w:{raw_width_diff_ratio:.2f};"
            f"raw_h:{raw_height_diff_ratio:.2f};raw_per:{raw_perimeter_diff_ratio:.2f};"
            f"model_area:{model_area_diff_ratio:.2f};model_per:{model_perimeter_diff_ratio:.2f};"
            f"model_long:{model_long_side_diff_ratio:.2f};model_rect:{model_rect_long_diff_ratio:.2f};model_larg:{model_rect_short_diff_ratio:.2f};short_per:{model_perimeter_short_ratio:.2f};"
            f"wire_diff:{model_wire_length_diff_ratio:.2f};wire_short:{model_wire_length_short_ratio:.2f};wire_abs:{wire_abs_diff_ratio:.2f};endpoints:{endpoint_diff:.0f};"
            f"ponta_local:{localized_tip_short_ratio:.2f};ponta_par:{paired_tip_short_ratio:.2f};pontas_orig:{original_endpoint_diff:.0f};"
            f"sim_dim:{dimensional_similarity_97:.2f};outline:{outline_similarity:.2f};"
            f"opening_ref:{model_opening_gap:.1f};opening_cur:{current_opening_gap:.1f};"
            f"opening_short:{opening_gap_short_ratio:.3f};closed_geom:{int(bool(closed_geometry_failure))};"
            f"refs:{int(model_stats.get('ref_count', 0))};"
            f"align_ref:{best_norm_match.get('ref_name','')};align_cur:{best_norm_match.get('cur_name','')};"
            f"outline_ref:{best_outline_match.get('ref_name','')};outline_cur:{best_outline_match.get('cur_name','')}"
        )

        # Os campos abaixo alimentam a confiança exibida/range. Quando houve
        # alinhamento por contorno, usamos os valores operacionais corrigidos;
        # isso permite que o range 70%~78% aprove a peça igual rotacionada.
        result_score_iou = float(max(0.0, min(1.0, shape_similarity)))
        result_area_diff = float(max(0.0, min(1.0, 1.0 - area_similarity)))
        result_hu_distance = float(max(0.0, min(1.0, 1.0 - hu_similarity)))

        # A posição da peça não é defeito. Quando o alinhamento canônico confirmou
        # desenho e dimensões, remove apenas falhas causadas por orientação/bbox.
        if canonical_position_ok:
            strong_physical_prefixes = (
                "medidas_fisicas_fora_do_gabarito:",
                "ponta_cortada_forte:",
                "ponta_cortada_pequena_confirmada:",
                "trecho_curto_ou_fora_do_gabarito",
                "ng_fisico_confirmado:",
            )
            has_strong_physical_failure = (
                bool(strong_physical_ng)
                or bool(small_tip_cut_confirmed)
                or bool(single_tip_short_confirmed)
                or any(
                    str(reason).startswith(strong_physical_prefixes)
                    for reason in reasons
                )
            )
            if not has_strong_physical_failure:
                approved = True
                reasons = [
                    r for r in reasons
                    if not str(r).startswith((
                        "similaridade_baixa:",
                        "confianca_baixa:",
                        "largura_real_diferente:",
                        "altura_real_diferente:",
                        "proporcao_real_diferente:",
                    ))
                ]

        # Captura fragmentada não representa um defeito físico.
        # Nos IDs 17/18/19 a caixa rotacionada estava correta, mas a máscara
        # continha apenas o anel/contorno, com área abaixo de 55% do gabarito.
        # Esse caso deve ser ignorado e repetido, nunca contabilizado como NG.
        capture_inconclusive = (
            area_similarity < 0.55
            and shape_similarity < 0.45
            and float(model_rect_long_diff_ratio) <= 0.070
            and float(model_rect_short_diff_ratio) <= 0.100
        )
        if capture_inconclusive:
            approved = False
            reasons.append(
                "captura_inconclusiva_segmentacao:"
                f"forma{shape_similarity:.3f}_"
                f"area{area_similarity:.3f}_"
                f"comp{model_rect_long_diff_ratio:.3f}_"
                f"larg{model_rect_short_diff_ratio:.3f}"
            )

        # Trava final absoluta: o alinhamento corrige posição e rotação,
        # mas nunca pode recuperar uma peça com uma ponta fisicamente menor.
        if small_tip_cut_confirmed or single_tip_short_confirmed:
            approved = False
            if not any(
                str(reason).startswith("ponta_cortada_pequena_confirmada:")
                for reason in reasons
            ):
                reasons.append(
                    "ponta_cortada_pequena_confirmada:"
                    f"ponta_par{paired_tip_short_ratio:.3f}_"
                    f"ponta_local{localized_tip_short_ratio:.3f}_"
                    f"forma{shape_similarity:.3f}_"
                    f"area{area_similarity:.3f}"
                )

        result = InspectionResult(
            approved=approved,
            model_name=model_name,
            best_reference=str(ref_data["path"]),
            score_iou=result_score_iou,
            area_diff_ratio=result_area_diff,
            hu_distance=result_hu_distance,
            match_count=0,
            inlier_ratio=0.0,
            reasons=reasons,
            elapsed_ms=0.0,
            evidence_path=None,
            item_id=None,
        )

        visuals = {
            "ref_bgr": ref_data["bgr"],
            "cur_bgr": candidate_bgr,
            "ref_bin": ref_bin,
            "cur_bin": cur_bin,
        }
        return result, visuals

    def _evaluate_candidate(
        self,
        model_name: str,
        ref_path: Path,
        ref_bgr,
        candidate_bgr,
        align,
        extra_reasons: list[str],
        comparison_mode: str,
    ) -> tuple[InspectionResult, dict]:
        ref_bin_raw = self._capillary_mask(ref_bgr)
        cur_bin_raw = self._capillary_mask(candidate_bgr)

        ref_raw_metrics = self._raw_mask_metrics(ref_bin_raw)
        cur_raw_metrics = self._raw_mask_metrics(cur_bin_raw)

        raw_area_diff_ratio = self._relative_diff(ref_raw_metrics["area"], cur_raw_metrics["area"])
        raw_width_diff_ratio = self._relative_diff(ref_raw_metrics["w"], cur_raw_metrics["w"])
        raw_height_diff_ratio = self._relative_diff(ref_raw_metrics["h"], cur_raw_metrics["h"])
        raw_aspect_diff_ratio = self._relative_diff(ref_raw_metrics["aspect"], cur_raw_metrics["aspect"])
        raw_extent_diff_ratio = self._relative_diff(ref_raw_metrics["extent"], cur_raw_metrics["extent"])
        raw_perimeter_diff_ratio = self._relative_diff(ref_raw_metrics["perimeter"], cur_raw_metrics["perimeter"])

        ref_skel_metrics = self._skeleton_metrics(ref_bin_raw)
        cur_skel_metrics = self._skeleton_metrics(cur_bin_raw)
        raw_skeleton_diff_ratio = self._relative_diff(ref_skel_metrics["length"], cur_skel_metrics["length"])
        endpoint_diff = abs(int(ref_skel_metrics["endpoints"]) - int(cur_skel_metrics["endpoints"]))

        ref_bin = self._normalize_mask_canvas(ref_bin_raw)
        cur_bin = self._normalize_mask_canvas(cur_bin_raw)

        iou = self._binary_iou(ref_bin, cur_bin)
        area_diff_ratio = self._area_diff_ratio(ref_bin, cur_bin)
        hu_distance = self._hu_distance(ref_bin, cur_bin)

        reasons: list[str] = list(extra_reasons)

        # Critério principal passa a ser forma normalizada.
        approved = True

        # Só derruba por alignment quando o frame alinhado foi usado e está muito ruim.
        if comparison_mode.startswith("aligned"):
            if align.match_count < max(8, self.cfg.inspection.pass_min_match_count // 2):
                reasons.append(f"matches_baixos:{align.match_count}")

            if align.inlier_ratio < max(0.15, self.cfg.inspection.pass_min_inlier_ratio * 0.5):
                reasons.append(f"inlier_ratio_baixo:{align.inlier_ratio:.2f}")

            if not align.success:
                reasons.append(f"alignment:{align.debug_message}")

        # Regras mais rígidas para evitar falso OK em capilar parecido/torto.
        # A versão anterior ainda aprovava peças parecidas porque a normalização
        # corrigia rotação/posição e deixava uma peça torta parecida com o gabarito.
        # Agora o OK exige mais compatibilidade de forma, área e confiança.
        # Critérios principais um pouco menos agressivos para não reprovar
        # o capilar correto quando ele estiver em pequena variação de posição.
        min_iou_required = 0.30
        max_area_diff_allowed = 0.46
        max_hu_allowed = 0.46
        min_confidence_required = 0.56

        # Travas reais mais fortes. Para aprovar, a peça precisa parecer com o
        # gabarito também no tamanho real dentro da ROI, não apenas na forma
        # normalizada.
        max_raw_area_diff_allowed = 0.34
        max_raw_width_diff_allowed = 0.38
        max_raw_height_diff_allowed = 0.38
        max_raw_aspect_diff_allowed = 0.42
        max_raw_extent_diff_allowed = 0.42

        # Travas específicas para peça cortada/deformada.
        # Se faltar um pedaço do capilar, normalmente muda o perímetro e o
        # comprimento do esqueleto, mesmo quando a caixa e a área ainda parecem parecidas.
        max_raw_perimeter_diff_allowed = 0.18
        max_raw_skeleton_diff_allowed = 0.16
        max_endpoint_diff_allowed = 999

        score = (
            (iou * 0.42)
            + (max(0.0, 1.0 - min(hu_distance, 1.0)) * 0.38)
            + (max(0.0, 1.0 - min(area_diff_ratio, 1.0)) * 0.15)
            + (align.inlier_ratio * 0.05)
        )

        approved = True
        real_size_failures: list[str] = []

        if raw_area_diff_ratio > max_raw_area_diff_allowed:
            real_size_failures.append(f"tamanho_real_diferente:{raw_area_diff_ratio:.2f}")

        if raw_width_diff_ratio > max_raw_width_diff_allowed:
            real_size_failures.append(f"largura_real_diferente:{raw_width_diff_ratio:.2f}")

        if raw_height_diff_ratio > max_raw_height_diff_allowed:
            real_size_failures.append(f"altura_real_diferente:{raw_height_diff_ratio:.2f}")

        if raw_aspect_diff_ratio > max_raw_aspect_diff_allowed:
            real_size_failures.append(f"proporcao_real_diferente:{raw_aspect_diff_ratio:.2f}")

        if raw_extent_diff_ratio > max_raw_extent_diff_allowed:
            real_size_failures.append(f"preenchimento_real_diferente:{raw_extent_diff_ratio:.2f}")

        cut_failures: list[str] = []

        if raw_perimeter_diff_ratio > max_raw_perimeter_diff_allowed:
            cut_failures.append(f"perimetro_diferente:{raw_perimeter_diff_ratio:.2f}")

        # Trava combinada para peça menor/deformada no caminho legado.
        # Aqui não existe estatística do modelo, então não usamos variáveis de
        # mediana do gabarito para evitar erro e falso NG por rotação.
        # BBox comum + skeleton não são prova suficiente de NG em peça rotacionada.
        # Mantemos apenas como alerta extremo.
        if raw_width_diff_ratio > 0.70 and raw_aspect_diff_ratio > 1.00 and raw_skeleton_diff_ratio > 0.30:
            cut_failures.append(
                f"comprimento_diferente:{raw_skeleton_diff_ratio:.2f}"
            )

        if raw_aspect_diff_ratio > 1.05 and raw_skeleton_diff_ratio > 0.14:
            cut_failures.append(f"proporcao_e_comprimento_diferentes:{raw_aspect_diff_ratio:.2f}")

        if raw_skeleton_diff_ratio > max_raw_skeleton_diff_allowed:
            cut_failures.append(f"comprimento_diferente:{raw_skeleton_diff_ratio:.2f}")

        if endpoint_diff > max_endpoint_diff_allowed:
            cut_failures.append(f"pontas_diferentes:{endpoint_diff}")

        if real_size_failures:
            reasons.extend(real_size_failures)
        if cut_failures:
            reasons.extend(cut_failures)

        # Bloqueios principais. Qualquer um destes reprova.
        if hu_distance > max_hu_allowed:
            approved = False
            reasons.append(f"forma_diferente:{hu_distance:.2f}")

        if iou < min_iou_required:
            approved = False
            reasons.append(f"iou_baixo:{iou:.2f}")

        if area_diff_ratio > max_area_diff_allowed:
            approved = False
            reasons.append(f"area_diferente:{area_diff_ratio:.2f}")

        if score < min_confidence_required:
            approved = False
            reasons.append(f"confidence_baixa:{score:.2f}")

        if (hu_distance > 0.38 and iou < 0.38) or (score < 0.58 and len(real_size_failures) >= 1):
            approved = False
            reasons.append("forma_torta_ou_diferente")

        # Qualquer sinal forte de corte/deformação reprova.
        if cut_failures:
            approved = False
            reasons.append("peca_cortada_ou_comprimento_diferente")

        # Se duas ou mais medidas reais forem diferentes, considera outro modelo.
        # Isso impede aprovar um capilar parecido só pela normalização da máscara.
        # Não reprova somente por largura/altura do bbox comum; a peça pode estar
        # girada. Corte/deformação continua sendo bloqueado por perímetro,
        # comprimento e medida rotacionada do gabarito.
        if len(real_size_failures) >= 3 and score < 0.62:
            approved = False
            reasons.append(f"medidas_reais_diferentes:{len(real_size_failures)}")

        # Recuperação removida nesta versão.
        # Motivo: ela permitia aprovar capilares parecidos/tortos quando a
        # normalização de rotação deixava a máscara artificialmente compatível.
        # Para liberar OK, todos os critérios principais precisam passar.

        reasons.append(
            f"debug_score:{score:.2f};iou:{iou:.2f};hu:{hu_distance:.2f};raw_area:{raw_area_diff_ratio:.2f};raw_w:{raw_width_diff_ratio:.2f};raw_h:{raw_height_diff_ratio:.2f};raw_per:{raw_perimeter_diff_ratio:.2f};raw_skel:{raw_skeleton_diff_ratio:.2f};endpoints:{endpoint_diff}"
        )

        result = InspectionResult(
            approved=approved,
            model_name=model_name,
            best_reference=str(ref_path),
            score_iou=float(iou),
            area_diff_ratio=float(area_diff_ratio),
            hu_distance=float(hu_distance),
            match_count=int(align.match_count),
            inlier_ratio=float(align.inlier_ratio),
            reasons=reasons,
            elapsed_ms=0.0,
            evidence_path=None,
            item_id=None,
        )

        visuals = {
            "ref_bgr": ref_bgr,
            "cur_bgr": candidate_bgr,
            "ref_bin": ref_bin,
            "cur_bin": cur_bin,
        }

        return result, visuals

    def _extract_main_object(self, mask: np.ndarray) -> np.ndarray:
        obj = metric_extract_main_object(mask, padding=0)
        return obj if obj is not None else mask

    def _rotate_to_canonical(self, obj: np.ndarray) -> np.ndarray:
        return metric_rotate_to_canonical(obj)

    def _normalize_mask_canvas(self, mask: np.ndarray, canvas_size: int = 320) -> np.ndarray:
        return metric_normalize_mask_canvas(mask, canvas_size=canvas_size)

    def _binary_iou(self, a: np.ndarray, b: np.ndarray) -> float:
        return metric_binary_iou(a, b)

    def _area_diff_ratio(self, a: np.ndarray, b: np.ndarray) -> float:
        return metric_area_diff_ratio(a, b)

    def _hu_distance(self, a: np.ndarray, b: np.ndarray) -> float:
        return metric_hu_distance(a, b)

    def _extract_debug_metrics_from_reasons(self, reasons: list[str] | None) -> dict:
        """Extrai métricas salvas no debug_score para mostrar na evidência."""
        metrics: dict[str, float] = {}
        for reason in reasons or []:
            if not isinstance(reason, str):
                continue
            if "debug_score:" not in reason:
                continue
            for part in reason.split(";"):
                if ":" not in part:
                    continue
                key, value = part.split(":", 1)
                key = key.strip()
                value = value.strip()
                try:
                    metrics[key] = float(value)
                except Exception:
                    pass
        return metrics

    def _main_reason_for_evidence(self, reasons: list[str] | None) -> str:
        """Escolhe um motivo curto para aparecer no painel e na evidência."""
        if reasons and reasons[0].startswith("2517:"):
            return reasons[0]
        for reason in reversed(reasons or []):
            if isinstance(reason, str) and reason.startswith("range_modelo_"):
                return reason[:100]
        ignore_prefixes = (
            "fast_cached",
            "fast_mode",
            "flip_h",
            "tempo_teste_ms",
            "debug_score",
            "DECISAO:",
            "CRITERIO:",
            "FORMA ",
            "AREA ",
            "CONFIANCA ",
            "DIMENSAO ",
            "CORTE/PONTA/MEDIDA:",
            "largura_real_diferente",
            "altura_real_diferente",
            "proporcao_real_diferente",
        )

        clean_reasons: list[str] = []
        for reason in reasons or []:
            if not isinstance(reason, str):
                continue
            reason = reason.strip()
            if not reason:
                continue
            if any(reason.startswith(prefix) for prefix in ignore_prefixes):
                continue
            clean_reasons.append(reason)

        for preferred in (
            "ponta_menor_que_gabarito",
            "ponta_maior_que_gabarito",
            "comprimento_rotacionado_fora_do_gabarito",
            "comprimento_do_fio_diferente_do_gabarito",
            "peca_cortada_ou_menor_que_gabarito",
            "ponta_cortada_comprimento_menor",
            "ponta_cortada_forte",
            "trecho_torto_ou_fora_do_gabarito",
            "forma_muito_diferente",
            "gabarito_match_dimensional_forte",
            "gabarito_match_tamanho_real",
            "gabarito_match_dimensional_seguro",
            "gabarito_2refs_match_dimensional",
            "gabarito_2refs_match_seguro",
            "criterios_combinados_ok",
            "referencia_especifica_ok",
        ):
            for reason in clean_reasons:
                if reason.startswith(preferred):
                    return preferred

        if clean_reasons:
            return clean_reasons[0][:100]

        return "criterios_combinados_ok" if reasons is not None else "sem_motivo"

    def _wrap_text_for_evidence(self, text: str, max_chars: int = 95) -> list[str]:
        words = str(text).split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def _build_evidence_info_lines(
        self,
        result: InspectionResult | None,
        approved: bool,
        confidence: float,
        elapsed_sec: float,
        item_id: str | int | None = None,
    ) -> list[str]:
        """Monta somente o resumo limpo gravado na evidência.

        Mantém o mesmo padrão exibido no painel lateral do sistema.
        Não grava texto explicativo longo na imagem para não poluir a evidência.
        """
        reasons = list(getattr(result, "reasons", []) or []) if result is not None else []
        metrics = self._extract_debug_metrics_from_reasons(reasons)

        iou = float(metrics.get("iou", getattr(result, "score_iou", 0.0) if result else 0.0))
        area_diff = float(getattr(result, "area_diff_ratio", 0.0) if result else 0.0)
        hu = float(metrics.get("hu", getattr(result, "hu_distance", 0.0) if result else 0.0))

        motivo = self._main_reason_for_evidence(reasons)
        evidence_item_id = str(
            item_id
            or getattr(result, "external_item_id", "")
            or getattr(result, "item_id", "")
            or ""
        ).strip()

        lines = []
        if evidence_item_id:
            lines.append(f"ID da peca: {evidence_item_id}")

        lines.extend([
            f"Resultado: {'APROVADO' if approved else 'REPROVADO'}",
            f"Confianca geral: {confidence * 100:.1f}%",
            f"Similaridade forma: {iou * 100:.1f}% | Area: {(1.0 - min(area_diff, 1.0)) * 100:.1f}%",
            f"Compatibilidade Hu: {max(0.0, 1.0 - min(hu, 1.0)) * 100:.1f}%",
            f"Tempo do teste: {elapsed_sec:.2f}s ({int(round(elapsed_sec * 1000))} ms)",
            f"Motivo: {motivo}",
        ])
        return lines


    def _format_px(self, value: float | int | None) -> str:
        try:
            return f"{float(value):.0f}"
        except Exception:
            return "0"

    def _draw_segmentation_overlay(self, image: np.ndarray, mask: np.ndarray, title: str = "PECA") -> tuple[np.ndarray, dict]:
        """Desenha o contorno detectado e medidas em pixels sobre a imagem.

        Esta visualizacao ajuda a conferir se a segmentacao pegou a peca inteira,
        principalmente as pontas. As medidas sao em pixels da ROI/imagem original,
        antes da normalizacao usada para comparar com o gabarito.
        """
        if image is None or getattr(image, "size", 0) == 0:
            empty = np.zeros((1, 1, 3), dtype=np.uint8)
            return empty, self._raw_mask_metrics(np.zeros((1, 1), dtype=np.uint8))

        vis = image.copy() if image.ndim == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        work_mask = (mask > 0).astype("uint8") * 255 if mask is not None else np.zeros(vis.shape[:2], dtype=np.uint8)
        metrics = self._raw_mask_metrics(work_mask)

        cnts, _ = cv2.findContours(work_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if cnts:
            contour = max(cnts, key=cv2.contourArea)
            x, y, w, h = cv2.boundingRect(contour)

            # Contorno verde mostra exatamente o que o sistema segmentou.
            cv2.drawContours(vis, [contour], -1, (0, 255, 0), 2)
            cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 255, 255), 2)

            # Skeleton amarelo mostra o caminho usado para estimar comprimento do capilar.
            try:
                skel = self._skeletonize_mask(work_mask)
                vis[skel > 0] = (0, 255, 255)

                binary = (skel > 0).astype(np.uint8)
                kernel = np.ones((3, 3), dtype=np.uint8)
                neighbors = cv2.filter2D(binary, -1, kernel, borderType=cv2.BORDER_CONSTANT)
                endpoint_pixels = np.column_stack(np.where((binary == 1) & (neighbors == 2)))
                for ey, ex in endpoint_pixels[:12]:
                    cv2.circle(vis, (int(ex), int(ey)), 5, (0, 0, 255), -1)
            except Exception:
                pass

        # Não escrevemos mais textos pequenos dentro das imagens superiores da
        # evidência, porque ficavam ilegíveis. As medidas aparecem com fonte maior
        # no painel branco inferior, onde é possível ler com clareza.
        return vis, metrics

    def _build_pixel_measurement_lines(self, ref_metrics: dict, cur_metrics: dict) -> list[str]:
        """Linhas resumidas com medidas em pixels para painel/evidencia."""
        area_diff = self._relative_diff(ref_metrics.get("area", 0.0), cur_metrics.get("area", 0.0)) * 100.0
        per_diff = self._relative_diff(ref_metrics.get("perimeter", 0.0), cur_metrics.get("perimeter", 0.0)) * 100.0
        wire_diff = self._relative_diff(ref_metrics.get("wire_length", 0.0), cur_metrics.get("wire_length", 0.0)) * 100.0
        box_w_diff = self._relative_diff(ref_metrics.get("w", 0.0), cur_metrics.get("w", 0.0)) * 100.0
        box_h_diff = self._relative_diff(ref_metrics.get("h", 0.0), cur_metrics.get("h", 0.0)) * 100.0
        rect_long_diff = self._relative_diff(ref_metrics.get("rect_long", 0.0), cur_metrics.get("rect_long", 0.0)) * 100.0
        rect_short_diff = self._relative_diff(ref_metrics.get("rect_short", 0.0), cur_metrics.get("rect_short", 0.0)) * 100.0

        return [
            f"Pixels atual: area {self._format_px(cur_metrics.get('area'))} px | perimetro {self._format_px(cur_metrics.get('perimeter'))} px | fio {self._format_px(cur_metrics.get('wire_length'))} px",
            f"Medida rotacionada atual: comprimento {self._format_px(cur_metrics.get('rect_long'))} px | largura {self._format_px(cur_metrics.get('rect_short'))} px | pontas {self._format_px(cur_metrics.get('endpoint_count'))}",
            f"Gabarito: area {self._format_px(ref_metrics.get('area'))} px | perimetro {self._format_px(ref_metrics.get('perimeter'))} px | fio {self._format_px(ref_metrics.get('wire_length'))} px",
            f"Medida rotacionada gabarito: comprimento {self._format_px(ref_metrics.get('rect_long'))} px | largura {self._format_px(ref_metrics.get('rect_short'))} px",
            f"Diferenca: area {area_diff:.1f}% | perimetro {per_diff:.1f}% | fio diag {wire_diff:.1f}% | comp/larg rot {rect_long_diff:.1f}%/{rect_short_diff:.1f}%",
            f"Obs: decisao usa comp/larg rot, area, perimetro e forma; fio/skeleton e apenas diagnostico.",
        ]

    def _save_evidence(
        self,
        model_name: str,
        ref_bgr,
        cur_bgr,
        ref_bin,
        cur_bin,
        approved: bool,
        confidence: float,
        elapsed_ms: float = 0.0,
        result: InspectionResult | None = None,
        item_id: str | int | None = None,
    ) -> str | None:
        if not self.cfg.app.save_evidences:
            return None

        now = datetime.now()
        stamp = now.strftime("%Y%m%d_%H%M%S")
        time_folder_stamp = now.strftime("%H%M%S")
        date_folder = now.strftime("%Y-%m-%d")
        uid = uuid.uuid4().hex[:6]
        status = "ok" if approved else "ng"
        status_label = "OK" if approved else "NG"
        elapsed_sec = max(0.0, float(elapsed_ms or 0.0) / 1000.0)
        evidence_item_id = str(
            getattr(result, "external_item_id", "")
            or item_id
            or getattr(result, "item_id", "")
            or ""
        ).strip()
        evidence_item_id = "".join(
            ch if ch.isalnum() or ch in {"-", "_"} else "_"
            for ch in evidence_item_id
        ).strip("_")
        id_part = f"_ID_{evidence_item_id}" if evidence_item_id else ""

        # Organização atual das evidências:
        # ai_module/evidences/<DATA>/<MODELO_CAPILAR>/<ok ou ng>/<arquivo.png>
        # Exemplo:
        # ai_module/evidences/2026-05-21/2504/ng/Evidencia_ID_84_153906_0.18s_a4e0.png
        #
        # Observação: não usamos mais evidences/ok nem evidences/ng na raiz.
        # Mantemos nomes sem espaço para evitar problema de URL no navegador/Docker.
        safe_model_name = "".join(
            ch if ch.isalnum() or ch in {"-", "_"} else "_"
            for ch in str(model_name or "modelo_sem_nome").strip()
        ).strip("_") or "modelo_sem_nome"

        # A raiz é sempre ai_module/evidences. Dentro dela ficam:
        # data -> modelo capilar -> ok/ng.
        status_dir = ensure_dir(self.evidences_dir / date_folder / safe_model_name / status)
        path = status_dir / (
            f"Evidencia{id_part}_{time_folder_stamp}_{elapsed_sec:.2f}s_{uid}.png"
        )

        ref_vis = ref_bgr if ref_bgr.ndim == 3 else cv2.cvtColor(ref_bgr, cv2.COLOR_GRAY2BGR)
        cur_vis = cur_bgr if cur_bgr.ndim == 3 else cv2.cvtColor(cur_bgr, cv2.COLOR_GRAY2BGR)

        # Evidencia visual da segmentacao original: contorno, bounding box,
        # skeleton e medidas em pixels antes da normalizacao.
        ref_mask_original = self._capillary_mask(ref_vis)
        cur_mask_original = self._capillary_mask(cur_vis)
        ref_vis_overlay, ref_px_metrics = self._draw_segmentation_overlay(ref_vis, ref_mask_original, "GABARITO")
        cur_title = f"TESTE ID {evidence_item_id}" if evidence_item_id else "TESTE"
        cur_vis_overlay, cur_px_metrics = self._draw_segmentation_overlay(cur_vis, cur_mask_original, cur_title)

        ref_bin_vis = cv2.cvtColor(ref_bin, cv2.COLOR_GRAY2BGR)
        cur_bin_vis = cv2.cvtColor(cur_bin, cv2.COLOR_GRAY2BGR)

        top = np.hstack([cv2.resize(ref_vis_overlay, (420, 240)), cv2.resize(cur_vis_overlay, (420, 240))])
        bottom = np.hstack([cv2.resize(ref_bin_vis, (420, 240)), cv2.resize(cur_bin_vis, (420, 240))])
        panel = np.vstack([top, bottom])

        # Fundo escuro para deixar os textos principais da evidência legíveis.
        cv2.rectangle(panel, (10, 6), (315, 215), (0, 0, 0), -1)
        cv2.putText(panel, f"Modelo: {model_name}", (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.82, (0, 255, 255), 2)
        cv2.putText(
            panel,
            f"Resultado: {'APROVADO' if approved else 'REPROVADO'}",
            (20, 58),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 255, 0) if approved else (0, 0, 255),
            2,
        )
        cv2.putText(panel, f"Confidence: {confidence:.2f}", (20, 88), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.putText(panel, f"Tempo teste: {elapsed_sec:.2f}s", (20, 118), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
        if evidence_item_id:
            cv2.putText(panel, f"ID peca: {evidence_item_id}", (20, 148), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 0), 2)
            cv2.putText(panel, f"Data: {date_folder}", (20, 178), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 0), 2)
            cv2.putText(panel, f"Status: {status.upper()}", (20, 208), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 0), 2)
        else:
            cv2.putText(panel, f"Data: {date_folder}", (20, 148), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 0), 2)
            cv2.putText(panel, f"Status: {status.upper()}", (20, 178), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 0), 2)

        # Painel detalhado gravado junto com a evidência.
        # Assim a imagem salva mostra a decisão, confiança, métricas e regra usada.
        info_lines: list[str] = []
        for line in self._build_evidence_info_lines(result, approved, confidence, elapsed_sec, item_id=evidence_item_id):
            info_lines.extend(self._wrap_text_for_evidence(line, max_chars=95))
        for line in self._build_pixel_measurement_lines(ref_px_metrics, cur_px_metrics):
            info_lines.extend(self._wrap_text_for_evidence(line, max_chars=95))

        info_h = max(230, 30 + (len(info_lines) * 28))
        info_panel = np.zeros((info_h, panel.shape[1], 3), dtype=np.uint8)
        info_panel[:, :] = (245, 245, 245)
        cv2.rectangle(info_panel, (0, 0), (panel.shape[1] - 1, info_h - 1), (80, 80, 80), 1)

        y = 30
        for idx, line in enumerate(info_lines):
            color = (0, 0, 0)
            thickness = 1
            font_scale = 0.62
            if idx == 0:
                color = (0, 140, 0) if approved else (0, 0, 210)
                thickness = 2
                font_scale = 0.66
            cv2.putText(info_panel, line, (14, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, thickness, cv2.LINE_AA)
            y += 28
            if y > info_h - 10:
                break

        panel = np.vstack([panel, info_panel])

        ok = imwrite_unicode(path, panel)
        if not ok:
            return None

        return str(path)


    def _get_api_outbox_dir(self) -> Path:
        """Pasta persistente dos resultados ainda não enviados à API."""
        return ensure_dir(self.cfg.root_dir / "pending_api_results")


    def _persist_pending_payload(self, payload: InspectionPayload, reason: str = "") -> Path | None:
        """Salva o payload em disco antes de abandonar uma tentativa de envio."""
        try:
            outbox = self._get_api_outbox_dir()
            payload_dict = asdict(payload)
            payload_dict["_pending_meta"] = {
                "saved_at": datetime.now().isoformat(),
                "last_error": str(reason or ""),
            }

            safe_item_id = "".join(
                ch if ch.isalnum() or ch in {"-", "_"} else "_"
                for ch in str(payload.item_id or "sem_id")
            ).strip("_") or "sem_id"

            final_path = outbox / f"{safe_item_id}_{uuid.uuid4().hex[:8]}.json"
            temp_path = final_path.with_suffix(".json.tmp")
            temp_path.write_text(
                json.dumps(payload_dict, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temp_path.replace(final_path)

            if logger is not None:
                logger.info(
                    "API",
                    f"Resultado salvo na fila offline: {payload.item_id}",
                )
            return final_path
        except Exception as exc:
            if logger is not None:
                logger.exception("API", "Falha ao salvar resultado na fila offline", exc)
            return None


    def _flush_pending_api_results(self, max_items: int = 50) -> tuple[int, int]:
        """Reenvia os resultados pendentes quando Docker/API voltarem.

        O arquivo só é apagado depois de confirmação positiva da API.
        Em caso de nova falha, mantém tudo em disco para a próxima tentativa.
        """
        sent = 0
        remaining = 0

        try:
            outbox = self._get_api_outbox_dir()
            pending_files = sorted(
                outbox.glob("*.json"),
                key=lambda path: path.stat().st_mtime,
            )
        except Exception:
            return 0, 0

        for pending_file in pending_files[: max(1, int(max_items))]:
            try:
                data = json.loads(pending_file.read_text(encoding="utf-8"))
                data.pop("_pending_meta", None)
                payload = InspectionPayload(**data)
                ok, msg = self.api.send(payload)

                if not ok:
                    remaining = len(list(outbox.glob("*.json")))
                    if logger is not None:
                        logger.debug(
                            "API",
                            f"Fila offline aguardando API: {payload.item_id} | {msg}",
                        )
                    break

                pending_file.unlink(missing_ok=True)
                sent += 1
                if logger is not None:
                    logger.info(
                        "API",
                        f"Resultado offline sincronizado: {payload.item_id}",
                    )
            except Exception as exc:
                # Arquivo inválido não é apagado automaticamente.
                if logger is not None:
                    logger.exception(
                        "API",
                        f"Falha ao sincronizar pendência {pending_file.name}",
                        exc,
                    )
                break

        try:
            remaining = len(list(self._get_api_outbox_dir().glob("*.json")))
        except Exception:
            pass

        return sent, remaining


    def _post_result(self, result: InspectionResult, turno: str = "1") -> None:
        """Envia resultado para API sem poluir terminal e sem bloquear produção.

        A evidência já foi salva localmente antes deste envio. Se a API estiver
        desligada, o APIClient entra em cooldown e esta função apenas registra
        um aviso compacto, sem imprimir payload enorme a cada peça.
        """

        # ID visual do teste, exemplo: 32, 33, 66.
        # Esse ID precisa aparecer na evidência, mas o dashboard já trabalhava
        # melhor com Item ID no formato do modelo, exemplo: 0458_66.
        piece_id = str(getattr(result, "item_id", "") or "").strip()
        api_item_id = str(
            getattr(result, "external_item_id", "")
            or self._build_external_item_id(result.model_name, piece_id)
        ).strip()
        api_track_id = piece_id or None

        motivos = list(getattr(result, "reasons", []) or [])
        if piece_id and not any(str(m).startswith("piece_id:") for m in motivos):
            motivos.append(f"piece_id:{piece_id}")
        if api_item_id and not any(str(m).startswith("external_item_id:") for m in motivos):
            motivos.append(f"external_item_id:{api_item_id}")

        resultado_visual = "APROVADO" if result.approved else "REPROVADO"

        instance_cfg = getattr(self.cfg, "instance", None)
        final_instance_id = getattr(instance_cfg, "id", "default") or "default"
        line_name = getattr(instance_cfg, "name", None)
        try:
            line_number = int(getattr(instance_cfg, "line_number", 1) or 1)
        except Exception:
            line_number = 1

        configured_side = (
            getattr(instance_cfg, "side", None)
            or getattr(instance_cfg, "line_side", None)
            or getattr(instance_cfg, "lado", None)
        )
        side = (
            str(configured_side).strip().upper()
            if configured_side
            else ("A" if line_number == 1 else "B")
        )

        payload = InspectionPayload(
            item_id=api_item_id,
            track_id=api_track_id,
            turno=str(turno),
            resultado=resultado_visual,
            confidence=self._rank(result),
            motivos=motivos,
            evidence_path=result.evidence_path,
            instance_id=final_instance_id,

            # Contrato de dados da Etapa 2.
            model_name=str(result.model_name or "").strip() or None,
            model_version="feature_alignment_v1",
            inspection_duration_ms=float(result.elapsed_ms or 0.0),
            line_number=line_number,
            line_name=str(line_name or final_instance_id),
            side=side,
            capilar_result=resultado_visual,
        )

        ok, msg = self.api.send(payload)

        if ok:
            if logger is not None:
                logger.debug(
                    "API",
                    f"Resultado publicado: {payload.item_id} | {payload.resultado} | turno={payload.turno}",
                )
            else:
                print(f"[API] Resultado publicado: {payload.item_id}")

            # A API voltou: aproveita para sincronizar resultados anteriores.
            self._flush_pending_api_results(max_items=100)
        else:
            # Nunca descarta resultado quando Docker/API estiverem desligados.
            self._persist_pending_payload(payload, reason=msg)
            if logger is not None:
                logger.debug(
                    "API",
                    f"Resultado aguardando sincronização: {payload.item_id} | {msg}",
                )
