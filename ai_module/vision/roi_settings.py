"""Geometry and independent, atomic ROI settings for each production line."""
import json
from pathlib import Path


def fit_viewport(frame_size, canvas_size):
    width, height = frame_size
    cw, ch = canvas_size
    scale = min(cw / width, ch / height)
    dw, dh = max(1, int(width * scale)), max(1, int(height * scale))
    return (cw - dw) // 2, (ch - dh) // 2, dw, dh


def preview_to_frame(point, frame_size, viewport):
    x, y = point
    ox, oy, dw, dh = viewport
    if not (ox <= x <= ox + dw and oy <= y <= oy + dh):
        return None
    width, height = frame_size
    return round((x - ox) * width / dw), round((y - oy) * height / dh)


def drag_roi(rect, handle, point, origin, frame_size):
    x1, y1, x2, y2 = rect
    width, height = frame_size
    px, py = point
    minimum = min(20, width, height)
    if handle == 'move':
        dx = max(-x1, min(width - x2, px - origin[0]))
        dy = max(-y1, min(height - y2, py - origin[1]))
        return x1 + dx, y1 + dy, x2 + dx, y2 + dy
    if 'w' in handle:
        x1 = max(0, min(x2 - minimum, px))
    if 'e' in handle:
        x2 = max(x1 + minimum, min(width, px))
    if 'n' in handle:
        y1 = max(0, min(y2 - minimum, py))
    if 's' in handle:
        y2 = max(y1 + minimum, min(height, py))
    return x1, y1, x2, y2


def _settings_path(root, line):
    return Path(root) / 'configs' / f'roi_linha_{max(1, int(line))}.json'


def load_roi(root, line):
    try:
        data = json.loads(_settings_path(root, line).read_text(encoding='utf-8'))
        rect = tuple(int(data[key]) for key in ('x1', 'y1', 'x2', 'y2'))
        x1, y1, x2, y2 = rect
        if 0 <= x1 < x2 and 0 <= y1 < y2:
            return rect
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def save_roi(root, line, rect):
    x1, y1, x2, y2 = (int(value) for value in rect)
    if not (0 <= x1 < x2 and 0 <= y1 < y2):
        raise ValueError('Área ROI inválida.')
    path = _settings_path(root, line)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(x1=x1, y1=y1, x2=x2, y2=y2), indent=2), encoding='utf-8')
    temporary.replace(path)
