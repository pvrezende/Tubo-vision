from __future__ import annotations

from pathlib import Path
import json
from typing import Any
import numpy as np
import cv2


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    ensure_dir(path.parent)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def imread_unicode(path: Path, flags=cv2.IMREAD_COLOR):
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, flags)
    except Exception:
        return None


def imwrite_unicode(path: Path, image, ext: str | None = None) -> bool:
    try:
        ensure_dir(path.parent)
        suffix = ext or path.suffix or ".png"
        success, buffer = cv2.imencode(suffix, image)
        if not success:
            return False
        buffer.tofile(str(path))
        return path.exists()
    except Exception:
        return False