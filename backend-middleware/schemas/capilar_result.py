from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from typing import List, Optional


class CapilarResultIn(BaseModel):
    inspection_id: Optional[int] = None
    instance_id: Optional[str] = None
    side: Optional[str] = None
    model_name: Optional[str] = None
    model_config = ConfigDict(protected_namespaces=())

    """Payload de entrada: resultado de inspeção capilar (igual ao POST /api/inspections)."""

    item_id: str = Field(..., min_length=1, max_length=64)
    track_id: Optional[str] = None
    timestamp_fim: datetime
    turno: str
    resultado: str  # APROVADO / REPROVADO
    confidence: Optional[float] = None
    motivos: Optional[List[str]] = None
    model_version: Optional[str] = None
    evidence_path: Optional[str] = None
    source_mode: str = "OFFLINE"
    image_data: Optional[str] = None
    timestamp_inicio: datetime
    elapsed_seconds: Optional[float] = None
    status: Optional[str] = None
    valor: Optional[int] = None


class CapilarResultOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=(), from_attributes=True)

    """Resposta: resultado de inspeção capilar persistido."""

    id: int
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
    created_at: datetime
