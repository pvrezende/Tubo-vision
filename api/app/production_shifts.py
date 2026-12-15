"""Use the same schedule implementation and configuration as the desktop."""
from pathlib import Path
import importlib.util

HERE = Path(__file__).resolve().parent
PACKAGED = HERE / 'elgin_schedule.py'
ROOT = HERE.parent / 'ai_module' if PACKAGED.exists() else HERE.parents[1] / 'ai_module'
source = PACKAGED if PACKAGED.exists() else ROOT / 'vision' / 'shift_schedule.py'
spec = importlib.util.spec_from_file_location('elgin_shift_schedule', source)
schedule = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schedule)


def status():
    return schedule.schedule_status(ROOT)
