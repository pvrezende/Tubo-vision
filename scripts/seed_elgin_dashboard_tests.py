"""Insere inspeções identificadas de teste no SQL Server via API do TuboVision."""

from __future__ import annotations

from datetime import datetime, timedelta

import requests


API_URL = "http://localhost:8002/api/inspections"
INSTANCE_ID = "linha_1"
NOW = datetime.now().replace(microsecond=0)
PREFIX = f"TESTE-ELGIN-{NOW:%Y%m%d-%H%M%S}"


def main() -> None:
    results = ("APROVADO", "APROVADO", "APROVADO", "REPROVADO", "APROVADO")
    created: list[str] = []

    for position, resultado in enumerate(results, start=1):
        item_id = f"{PREFIX}-{position:02d}"
        payload = {
            "item_id": item_id,
            "track_id": item_id,
            "timestamp_fim": (NOW + timedelta(seconds=position)).isoformat(),
            "turno": "T2",
            "resultado": resultado,
            "capilar_result": resultado,
            "confidence": 0.96 if resultado == "APROVADO" else 0.68,
            "inspection_duration_ms": 120.0 + position,
            "motivos": ([] if resultado == "APROVADO" else ["Registro de teste"]),
            "failure_category": (None if resultado == "APROVADO" else "TESTE"),
            "failure_reason": (None if resultado == "APROVADO" else "Validação da dashboard"),
            "model_name": "0458",
            "model_version": "0458",
            "instance_id": INSTANCE_ID,
            "line_number": 1,
            "line_name": "Linha 1 - Esteira 1",
            "side": "A",
            "camera_id": "camera-teste",
            "camera_index": 1,
            "source_mode": "TESTE",
        }
        response = requests.post(
            API_URL,
            params={"instance_id": INSTANCE_ID},
            json=payload,
            timeout=15,
        )
        response.raise_for_status()
        created.append(item_id)

    print(f"{len(created)} registros de teste inseridos no banco da Elgin.")
    for item_id in created:
        print(item_id)


if __name__ == "__main__":
    main()
