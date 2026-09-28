from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class PedalEvent(BaseModel):
    """Modelo para eventos gerados pela pedaleira (start/stop)."""
    id: Optional[int] = None
    equipamento: Optional[str] = "01"
    event_type: str  # e.g. "start", "stop"
    timestamp: Optional[datetime] = None
    source: Optional[str] = None
    raw: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True