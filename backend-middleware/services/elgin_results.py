"""Middleware compatibility layer. Inspections are owned by the main API."""
from datetime import datetime

import httpx
from sqlalchemy import text

from database import engine
from models.capilar_result import CapilarResult
from models.pedal_event import PedalEvent


class ElginResults:
    def get_all(self, limit=None):
        top = "" if limit is None else f"TOP ({max(1,int(limit))})"
        with engine.connect() as conn:
            return [CapilarResult(**row) for row in conn.execute(text(
                f"SELECT {top} * FROM dbo.inspections ORDER BY timestamp_fim DESC, id DESC")).mappings()]

    def get_by_id(self, result_id):
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM dbo.inspections WHERE id=:id"),
                               {"id": result_id}).mappings().first()
            return CapilarResult(**row) if row else None

    def create(self, payload):
        result_id = payload.inspection_id
        if result_id is None:
            # Legacy callers submit via the main API. It sends the notification
            # with its assigned id once the transaction is committed.
            import os
            url = os.environ["MAIN_API_URL"].rstrip("/") + "/api/inspections"
            response = httpx.post(url, json=payload.model_dump(mode="json", exclude_none=True), timeout=15)
            response.raise_for_status()
            result_id = response.json()["id"]
        result = self.get_by_id(result_id)
        if not result or result.item_id != payload.item_id.strip():
            raise ValueError("Inspecao ausente ou divergente na Elgin")
        return result


class ElginPedal:
    def create(self, payload):
        params = payload.model_dump(exclude={"id"})
        params["created_at"] = datetime.utcnow()
        with engine.begin() as conn:
            event_id = conn.scalar(text("""
                INSERT INTO dbo.pedal_events(equipamento,event_type,[timestamp],source,raw,created_at)
                OUTPUT inserted.id VALUES (:equipamento,:event_type,:timestamp,:source,:raw,:created_at)
            """), params)
        return self.get_by_id(event_id)

    def get_by_id(self, event_id):
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM dbo.pedal_events WHERE id=:id"),
                               {"id": event_id}).mappings().first()
            return PedalEvent(**row) if row else None

    def get_latest(self, limit=10):
        with engine.connect() as conn:
            return [PedalEvent(**row) for row in conn.execute(text(
                f"SELECT TOP ({max(0,int(limit))}) * FROM dbo.pedal_events ORDER BY id DESC")).mappings()]
