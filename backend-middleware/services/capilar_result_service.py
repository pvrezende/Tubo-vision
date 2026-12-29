import json
import sqlite3
import os
import base64
from typing import Optional

from models.capilar_result import CapilarResult
from schemas.capilar_result import CapilarResultIn


class CapilarResultService:
    """Serviço: recebe e armazena resultado de inspeção capilar (capilar-result)."""

    def __init__(self) -> None:
        # Em Docker: SQLITE_DB_PATH=/app/data/capilar_results.db (volume persiste entre restarts)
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
                CREATE TABLE IF NOT EXISTS capilar_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL,
                    track_id TEXT,
                    timestamp_fim TEXT NOT NULL,
                    turno TEXT NOT NULL,
                    resultado TEXT NOT NULL,
                    confidence REAL,
                    motivos_json TEXT,
                    model_version TEXT,
                    evidence_path TEXT,
                    source_mode TEXT NOT NULL,
                    image_data BLOB,
                    created_at TEXT DEFAULT (datetime('now'))
                )
            ''')
            # Migração leve para DBs legados: CREATE TABLE IF NOT EXISTS não adiciona
            # colunas em tabelas já existentes. Garantimos colunas usadas no INSERT.
            existing_cols = {
                row[1] for row in conn.execute("PRAGMA table_info(capilar_results)").fetchall()
            }

            if "evidence_path" not in existing_cols:
                conn.execute("ALTER TABLE capilar_results ADD COLUMN evidence_path TEXT")
            if "source_mode" not in existing_cols:
                conn.execute("ALTER TABLE capilar_results ADD COLUMN source_mode TEXT NOT NULL DEFAULT 'OFFLINE'")
            if "image_data" not in existing_cols:
                conn.execute("ALTER TABLE capilar_results ADD COLUMN image_data BLOB")
            if "created_at" not in existing_cols:
                conn.execute("ALTER TABLE capilar_results ADD COLUMN created_at TEXT")

            conn.commit()

    def get_all(self) -> list[CapilarResult]:
        """Lista todos os resultados."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute('SELECT * FROM capilar_results ORDER BY id DESC').fetchall()
            results = []
            for row in rows:
                try:
                    results.append(self._row_to_result(row))
                except Exception as e:
                    print(f"Pulando linha inválida {row}: {e}")
            return results

    def get_by_id(self, result_id: int) -> Optional[CapilarResult]:
        """Busca um resultado por ID."""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute('SELECT * FROM capilar_results WHERE id = ?', (result_id,)).fetchone()
            return self._row_to_result(row) if row else None

    def _row_to_result(self, row) -> CapilarResult:
        from datetime import datetime
        import base64
        image_data = None
        created_at = None
        # image_data column index = 11 (may be None)
        if len(row) > 11 and row[11] is not None:
            image_data = base64.b64encode(row[11]).decode('utf-8')
        # created_at column index = 12 (may be missing in older DB rows)
        if len(row) > 12 and row[12]:
            try:
                created_at = datetime.fromisoformat(row[12])
            except Exception:
                created_at = None
        # fallback: use timestamp_fim as created_at if missing
        if created_at is None:
            try:
                created_at = datetime.fromisoformat(row[3])
            except Exception:
                created_at = datetime.utcnow()

        return CapilarResult(
            id=row[0],
            item_id=row[1],
            track_id=row[2],
            timestamp_fim=datetime.fromisoformat(row[3]),
            turno=row[4],
            resultado=row[5],
            confidence=row[6],
            motivos_json=row[7],
            model_version=row[8],
            evidence_path=row[9],
            source_mode=row[10],
            image_data=image_data,
            created_at=created_at,
        )

    def create(self, payload: CapilarResultIn) -> CapilarResult:
        """Recebe um capilar-result (mesmo formato de routes.create_inspection / seed_inspections)."""
        resultado = payload.resultado.strip().upper()

        motivos_json = None
        if payload.motivos is not None:
            motivos_json = json.dumps(payload.motivos, ensure_ascii=False)

        source_mode = (payload.source_mode or "OFFLINE").strip().upper()

        image_data_bytes = None
        evidence_path = None
        if payload.image_data:
            if isinstance(payload.image_data, str):
                image_data_bytes = base64.b64decode(payload.image_data)
            else:
                image_data_bytes = payload.image_data
            
            # Save image to file, always generate a flat filename
            evidence_path = f"{payload.item_id}_{payload.timestamp_fim.isoformat().replace(':', '-')}.jpg"
            image_path = os.path.join('/app/evidencias', evidence_path)
            os.makedirs(os.path.dirname(image_path), exist_ok=True)
            with open(image_path, 'wb') as f:
                f.write(image_data_bytes)
            print(f"Saved image to {image_path}, evidence_path: {evidence_path}")

        with sqlite3.connect(self.db_path) as conn:
            try:
                cursor = conn.execute('''
                    INSERT INTO capilar_results (
                        item_id, track_id, timestamp_fim, turno, resultado, confidence,
                        motivos_json, model_version, evidence_path, source_mode, image_data, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    payload.item_id,
                    payload.track_id,
                    payload.timestamp_fim.isoformat(),
                    str(payload.turno),
                    resultado,
                    payload.confidence,
                    motivos_json,
                    payload.model_version,
                    evidence_path,
                    source_mode,
                    image_data_bytes,
                    __import__('datetime').datetime.utcnow().isoformat(),
                ))
                result_id = cursor.lastrowid
                conn.commit()
            except Exception as e:
                raise ValueError(f"Erro ao inserir no banco: {e}")

        return self.get_by_id(result_id)


if os.getenv("TUBOVISION_DB") == "elgin":
    from services.elgin_results import ElginResults
    capilar_result_service = ElginResults()
else:
    capilar_result_service = CapilarResultService()
