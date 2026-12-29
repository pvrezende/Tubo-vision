from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
import json
import logging
import os
import re
from uuid import uuid4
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
        self._checked_counts = {}

    def list_models(self) -> list[str]:
        items = []
        for p in self.models_dir.iterdir():
            if p.is_dir() and p.name != ".keep":
                self.get_references(p.name)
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
        self.get_references(model_name)
        return model_dir

    def save_reference(self, model_name: str, roi_bgr) -> Path:
        if roi_bgr is None:
            raise RuntimeError("ROI está vazia (None).")

        if getattr(roi_bgr, "size", 0) == 0:
            raise RuntimeError("ROI está vazia; nada para salvar.")

        model_dir = self.create_model(model_name)
        refs_dir = ensure_dir(model_dir / "refs")

        success, buffer = cv2.imencode(".png", roi_bgr)
        if not success:
            raise RuntimeError("Falha ao codificar a imagem da referência em PNG.")

        # A e B compartilham a pasta. Publique apenas PNGs completos, sem substituir.
        numbers = (int(m[1]) for p in refs_dir.iterdir()
                   if (m := re.fullmatch(r"ref_([0-9]+)\.png", p.name, re.I)))
        index = max(numbers, default=0) + 1
        temp = refs_dir / f".{uuid4().hex}.tmp"
        try:
            temp.write_bytes(buffer.tobytes())
            while True:
                path = refs_dir / f"ref_{index:03d}.png"
                try:
                    if os.name == "nt":
                        temp.rename(path)  # Windows recusa destino existente.
                    else:
                        os.link(temp, path)
                    break
                except FileExistsError:
                    index += 1
        finally:
            temp.unlink(missing_ok=True)
        self.get_references(model_name)
        return path

    def get_references(self, model_name: str) -> list[Path]:
        refs_dir = self.models_dir / model_name / "refs"
        if not refs_dir.exists():
            return []
        refs = sorted(p for p in refs_dir.iterdir() if p.suffix.lower() == ".png" and p.is_file())
        metadata = refs_dir.parent / "metadata.json"
        try:
            # Evita reler JSON em cada inspeção. Uma mudança na contagem ou
            # no cadastro invalida o cache, inclusive entre processos.
            stat = metadata.stat()
            key = (len(refs), stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if self._checked_counts.get(metadata) != key:
                data = json.loads(metadata.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict):
                    raise ValueError("Cadastro inválido")
                if data.get("reference_count") != len(refs):
                    data["reference_count"] = len(refs)
                    data["updated_at"] = datetime.now().isoformat()
                    temp = metadata.with_name(f".{uuid4().hex}.tmp")
                    try:
                        write_json(temp, data)
                        temp.replace(metadata)
                    finally:
                        temp.unlink(missing_ok=True)
                else:
                    self._checked_counts[metadata] = key
        except (OSError, ValueError):
            logging.exception("Falha ao conferir %s. Cadastro preservado.", metadata)
        return refs

    def set_selected_model(self, model_name: str) -> None:
        write_json(self.selected_file, {"selected_model": model_name})

    def get_selected_model(self) -> str:
        data = read_json(self.selected_file, {})
        return str(data.get("selected_model") or self.cfg.app.default_model or "")
