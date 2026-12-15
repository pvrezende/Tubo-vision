"""Persist a driver-confirmed lens position separately for each line/camera."""
import json
import math
from pathlib import Path


def _path(root, line, camera):
    return Path(root) / 'configs' / f'focus_linha_{int(line)}_camera_{int(camera)}.json'


def load_focus(root, line, camera):
    try:
        value = float(json.loads(_path(root, line, camera).read_text(encoding='utf-8'))['focus'])
        if math.isfinite(value) and value >= 0:
            return value
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def save_focus(root, line, camera, value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError('O driver não retornou uma posição válida de foco.')
    path = _path(root, line, camera)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'focus': value}, indent=2), encoding='utf-8')
    temporary.replace(path)
