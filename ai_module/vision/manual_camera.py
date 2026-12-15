"""Windows camera controls: setting a value also selects manual mode.

MSMF's AUTOFOCUS/AUTO_EXPOSURE toggles can overwrite the value with zero.
Write the actual property instead, preserving the value read before switching.
"""
import math
import cv2


def hold_manual(cap, prop, automatic_prop, value=None):
    try:
        target = float(cap.get(prop) if value is None else value)
        # Windows exposure is logarithmic; zero is also the unsupported getter value.
        valid = math.isfinite(target) and (target < 0 if prop == cv2.CAP_PROP_EXPOSURE else target >= 0)
        if not valid:
            return False, f'valor indisponível: {target}'
        backend = cap.getBackendName().upper()
        if backend not in ('MSMF', 'DSHOW'):
            return False, f'backend não validado: {backend}'
        accepted = bool(cap.set(prop, target))
        actual = float(cap.get(prop))
        automatic = float(cap.get(automatic_prop))
        confirmed = accepted and math.isclose(actual, target, rel_tol=0, abs_tol=0.01) and automatic == 0
        return confirmed, f'backend={backend}, solicitado={target}, lido={actual}, auto={automatic}, aceito={accepted}'
    except Exception as exc:
        return False, str(exc)
