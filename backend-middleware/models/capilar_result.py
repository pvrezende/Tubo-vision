from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class CapilarResult(BaseModel):
    """Modelo de domínio: resultado de inspeção capilar.

    Mantido como Pydantic apenas — o backend-middleware usa SQLite via sqlite3
    (serviço `capilar_result_service.py`) para persistência. Removido o modelo
    SQLAlchemy para evitar dependência desnecessária a bancos externos.
    """

    id: Optional[int] = None
    item_id: str
    track_id: Optional[str] = None
    timestamp_fim: datetime
    turno: str
    resultado: str
    confidence: Optional[float] = None
    motivos_json: Optional[str] = None
    model_version: Optional[str] = None
    evidence_path: Optional[str] = None
    source_mode: str
    image_data: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True
