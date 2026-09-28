from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
import cv2
from .config import Config
from .storage import ensure_dir, read_json, write_json


@dataclass
class ModelReference:
    model_name: str
    image_path: Path


class ModelRegistry:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.models_dir = ensure_dir(cfg.root_dir / "models")
        self.samples_dir = ensure_dir(cfg.root_dir / "samples")
        self.selected_file = cfg.root_dir / cfg.runtime.last_model_file

    def list_models(self) -> list[str]:
        items = []
        for p in self.models_dir.iterdir():
            if p.is_dir():
                items.append(p.name)
        return sorted(items)

    def model_exists(self, model_name: str) -> bool:
        return (self.models_dir / model_name).is_dir()

    def create_model(self, model_name: str) -> Path:
        model_dir = ensure_dir(self.models_dir / model_name)
        ensure_dir(model_dir / "refs")
        metadata = model_dir / "metadata.json"
        if not metadata.exists():
            write_json(metadata, {
                "model_name": model_name,
                "created_at": datetime.now().isoformat(),
                "reference_count": 0,
            })
        return model_dir

    def save_reference(self, model_name: str, roi_bgr) -> Path:
        if roi_bgr is None:
            raise RuntimeError("ROI está vazia (None).")

        if getattr(roi_bgr, "size", 0) == 0:
            raise RuntimeError("ROI está vazia; nada para salvar.")

        model_dir = self.create_model(model_name)
        refs_dir = ensure_dir(model_dir / "refs")

        existing = sorted(refs_dir.glob("ref_*.png"))
        next_idx = len(existing) + 1
        path = refs_dir / f"ref_{next_idx:03d}.png"

        success, buffer = cv2.imencode(".png", roi_bgr)
        if not success:
            raise RuntimeError("Falha ao codificar a imagem da referência em PNG.")

        buffer.tofile(str(path))

        if not path.exists():
            raise RuntimeError(f"Falha ao salvar referência em: {path}")

        metadata_path = model_dir / "metadata.json"
        metadata = read_json(metadata_path, {"model_name": model_name})
        metadata["reference_count"] = next_idx
        metadata["updated_at"] = datetime.now().isoformat()
        write_json(metadata_path, metadata)

        return path

    def get_references(self, model_name: str) -> list[Path]:
        refs_dir = self.models_dir / model_name / "refs"
        if not refs_dir.exists():
            return []
        return sorted(refs_dir.glob("*.png"))

    def set_selected_model(self, model_name: str) -> None:
        write_json(self.selected_file, {"selected_model": model_name})

    def get_selected_model(self) -> str:
        data = read_json(self.selected_file, {})
        return str(data.get("selected_model") or self.cfg.app.default_model or "")