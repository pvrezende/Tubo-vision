from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict
import os
import yaml




@dataclass
class InstanceConfig:
    id: str
    name: str
    line_number: int
    heartbeat_enabled: bool
    heartbeat_interval_sec: float


@dataclass
class AppConfig:
    title: str
    default_model: str
    save_evidences: bool


@dataclass
class CameraConfig:
    index: int
    width: int
    height: int
    fps: int
    warmup_frames: int
    scan_max_index: int


@dataclass
class ROIConfig:
    enabled: bool
    x1: int
    y1: int
    x2: int
    y2: int


@dataclass
class BinarizationConfig:
    method: str
    threshold: int
    adaptive_block_size: int
    adaptive_c: int
    blur_ksize: int
    invert: bool
    morph_open_iter: int
    morph_close_iter: int


@dataclass
class AlignmentConfig:
    orb_nfeatures: int
    good_match_ratio: float
    min_matches: int
    min_inliers: int
    ransac_reproj_threshold: float


@dataclass
class InspectionRules:
    pass_min_iou: float
    pass_max_area_diff_ratio: float
    pass_max_hu_distance: float
    pass_min_match_count: int
    pass_min_inlier_ratio: float
    approve_on_first_pass: bool


@dataclass
class APIConfig:
    enabled: bool
    base_url: str
    timeout_sec: float
    turno: str
    source_mode: str


@dataclass
class RuntimeConfig:
    selected_camera_file: str
    last_model_file: str
    evidences_dir: str


@dataclass
class Config:
    root_dir: Path
    app: AppConfig
    camera: CameraConfig
    roi: ROIConfig
    binarization: BinarizationConfig
    alignment: AlignmentConfig
    inspection: InspectionRules
    api: APIConfig
    runtime: RuntimeConfig
    instance: InstanceConfig


def _load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_config(config_path: str | Path | None = None) -> Config:
    root_dir = Path(__file__).resolve().parents[1]
    path = Path(config_path) if config_path else root_dir / "configs" / "default.yaml"
    raw = _load_yaml(path)

    instance_raw = dict(raw.get("instance", {}) or {})
    instance_raw.setdefault("id", "linha_1")
    instance_raw.setdefault("name", "Linha 1 - Esteira 1")
    instance_raw.setdefault("line_number", 1)
    instance_raw.setdefault("heartbeat_enabled", True)
    instance_raw.setdefault("heartbeat_interval_sec", 5.0)

    env_instance_id = os.getenv("TUBOVISION_INSTANCE_ID")
    env_instance_name = os.getenv("TUBOVISION_INSTANCE_NAME")
    env_line_number = os.getenv("TUBOVISION_LINE_NUMBER")
    env_camera_index = os.getenv("TUBOVISION_CAMERA_INDEX")

    if env_instance_id:
        instance_raw["id"] = env_instance_id.strip()
    if env_instance_name:
        instance_raw["name"] = env_instance_name.strip()
    if env_line_number:
        try:
            instance_raw["line_number"] = int(env_line_number)
        except ValueError:
            pass

    camera_raw = dict(raw.get("camera", {}) or {})
    if env_camera_index:
        try:
            camera_raw["index"] = int(env_camera_index)
        except ValueError:
            pass

    cfg = Config(
        root_dir=root_dir,
        app=AppConfig(**raw.get("app", {})),
        camera=CameraConfig(**camera_raw),
        roi=ROIConfig(**raw.get("roi", {})),
        binarization=BinarizationConfig(**raw.get("binarization", {})),
        alignment=AlignmentConfig(**raw.get("alignment", {})),
        inspection=InspectionRules(**raw.get("inspection", {})),
        api=APIConfig(**raw.get("api", {})),
        runtime=RuntimeConfig(**raw.get("runtime", {})),
        instance=InstanceConfig(**instance_raw),
    )
    from .roi_settings import load_roi
    saved_roi = load_roi(root_dir, cfg.instance.line_number)
    if saved_roi is not None:
        cfg.roi = ROIConfig(True, *saved_roi)
    return cfg
