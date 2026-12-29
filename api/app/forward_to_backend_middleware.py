"""
Encaminha a inspeção para o backend-middleware.
O frontend lê os dados de GET /api/capilar-results no backend-middleware.
"""
import logging
from .config import BACKEND_MIDDLEWARE_URL
from .schemas import InspectionIn

logger = logging.getLogger(__name__)


def forward_inspection_to_backend_middleware(payload: InspectionIn, inspection_id: int | None = None) -> None:
    base = (BACKEND_MIDDLEWARE_URL or "").strip()
    if not base:
        logger.debug("BACKEND_MIDDLEWARE_URL não definido; inspeção não encaminhada ao backend-middleware (frontend não verá aqui).")
        return
    url = base.rstrip("/") + "/api/capilar-results"
    try:
        import requests
        body = payload.model_dump(mode='json')
        body['inspection_id'] = inspection_id

        # O backend-middleware exige campos adicionais para o fluxo de timer/vazao.
        # Para manter compatibilidade com chamadas antigas, preenchemos defaults
        # quando esses campos não vierem do produtor da inspeção.
        body.setdefault("timestamp_inicio", body.get("timestamp_fim"))
        body.setdefault("elapsed_seconds", None)
        body.setdefault("status", None)
        body.setdefault("valor", None)

        r = requests.post(url, json=body, timeout=5)
        r.raise_for_status()
    except Exception as e:
        logger.warning("Forward to backend-middleware failed: %s", e)
