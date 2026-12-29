import sqlite3
import os
from datetime import datetime
from typing import Optional, List

from models.pedal_event import PedalEvent


class PedalService:
    def __init__(self) -> None:
        self.db_path = os.environ.get("SQLITE_DB_PATH") or os.path.join(
            os.path.dirname(__file__), "..", "capilar_results.db"
        )
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS pedal_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    equipamento TEXT,
                    event_type TEXT NOT NULL,
                    timestamp TEXT,
                    source TEXT,
                    raw TEXT,
                    created_at TEXT DEFAULT (datetime('now'))
                )
            ''')
            conn.commit()

    def create(self, payload: PedalEvent) -> PedalEvent:
        ts = payload.timestamp.isoformat() if payload.timestamp else None
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute('''
                INSERT INTO pedal_events (equipamento, event_type, timestamp, source, raw, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (
                payload.equipamento,
                payload.event_type,
                ts,
                payload.source,
                payload.raw,
                datetime.utcnow().isoformat(),
            ))
            event_id = cursor.lastrowid
            conn.commit()
        return self.get_by_id(event_id)

    def get_by_id(self, event_id: int) -> Optional[PedalEvent]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute('SELECT * FROM pedal_events WHERE id = ?', (event_id,)).fetchone()
            if not row:
                return None
            return self._row_to_event(row)

    def _row_to_event(self, row) -> PedalEvent:
        from datetime import datetime
        created_at = None
        if len(row) > 6 and row[6]:
            try:
                created_at = datetime.fromisoformat(row[6])
            except Exception:
                created_at = None
        ts = None
        if row[3]:
            try:
                ts = datetime.fromisoformat(row[3])
            except Exception:
                ts = None
        return PedalEvent(
            id=row[0],
            equipamento=row[1],
            event_type=row[2],
            timestamp=ts,
            source=row[4],
            raw=row[5],
            created_at=created_at,
        )

    def get_latest(self, limit: int = 10) -> List[PedalEvent]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute('SELECT * FROM pedal_events ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
            return [self._row_to_event(r) for r in rows]


if os.getenv("TUBOVISION_DB") == "elgin":
    from services.elgin_results import ElginPedal
    pedal_service = ElginPedal()
else:
    pedal_service = PedalService()