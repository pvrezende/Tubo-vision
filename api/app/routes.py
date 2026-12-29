from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

from .dashboard_sql import dashboard_sql
from .db import get_db
from .production_shifts import status as production_shift_status
from .models import Inspection, LineRuntimeStatus, MachineStatePeriod
from .schemas import (
    CapilarResultUpdate,
    FlowResultUpdate,
    HourlyPoint,
    InspectionIn,
    InspectionOut,
    InstanceHeartbeatIn,
    InstanceHeartbeatOut,
    LineRuntimeStatusOut,
    SummaryOut,
    MachineStateEventIn,
    MachineStopReasonUpdate,
    MachineStatePeriodOut,
)


router = APIRouter(prefix="/api")


@router.get('/production-report')
def production_report(start: date, end: date, turno: str = 'todos', db: Session = Depends(get_db)):
    from .production_report import build_report
    if end < start or (end-start).days > 365:
        raise HTTPException(400, 'Selecione um período válido de até 366 dias.')
    if turno not in {'todos','1','2','3'}:
        raise HTTPException(400, 'Turno inválido.')
    now = _utcnow()
    if start > now.date():
        raise HTTPException(400, 'A data inicial não pode estar no futuro.')
    lo = datetime.combine(start, datetime.min.time())
    hi = min(datetime.combine(end+timedelta(days=1), datetime.min.time()), now)
    _close_stale_machine_periods(db, now)
    periods = db.query(MachineStatePeriod).filter(MachineStatePeriod.started_at < hi,
        or_(MachineStatePeriod.finished_at.is_(None), MachineStatePeriod.finished_at > lo)).all()
    columns = ['side','timestamp_fim','resultado','capilar_result','model_name','instance_id','item_id']
    inspections = db.query(*(getattr(Inspection,c) for c in columns)).filter(
        Inspection.timestamp_fim >= lo, Inspection.timestamp_fim < hi).order_by(Inspection.id.asc()).all()
    fields = ['side','started_at','finished_at','state','stop_reason','stop_reason_detail']
    from .engineering import registry_data
    engineering = registry_data(db)
    report = build_report(lo,hi,turno,[{k:getattr(p,k) for k in fields} for p in periods],
        [dict(zip(columns,row)) for row in inspections],now,engineering.get('plans',[]))
    report['engineering_revision'] = engineering['revision']
    report['requested_end'] = end.isoformat()
    return report


@router.get('/production-shifts')
def get_production_shifts():
    return production_shift_status()

logger = logging.getLogger(__name__)

ACTIVE_INSTANCE_HEARTBEATS: dict[str, dict] = {}
ACTIVE_TIMEOUT_SECONDS = 20

VALID_RESULTS = {"APROVADO", "REPROVADO"}
VALID_LINE_STATUS = {"ONLINE", "OFFLINE", "ATENCAO", "PARADA"}
VALID_CAMERA_STATUS = {
    "ONLINE",
    "OFFLINE",
    "INSTAVEL",
    "RECONECTANDO",
    "SEM_FRAME",
}

# Proteção de idempotência por inspeção. O API roda em um único processo Uvicorn
# no Docker atual; locks por chave evitam duas threads gravarem o mesmo item ao
# mesmo tempo enquanto o banco é consultado/atualizado.
_inspection_idempotency_guard = threading.Lock()
_inspection_idempotency_locks: dict[str, threading.Lock] = {}


def _inspection_lock(instance_id: str, item_id: str) -> threading.Lock:
    key = f"{instance_id}::{item_id}"
    with _inspection_idempotency_guard:
        lock = _inspection_idempotency_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _inspection_idempotency_locks[key] = lock
        return lock



MACHINE_TIMEZONE_NAME = os.getenv("TIMEZONE", "America/Manaus")
try:
    MACHINE_TIMEZONE = ZoneInfo(MACHINE_TIMEZONE_NAME)
except Exception:
    logger.warning("Timezone inválido %s; usando America/Manaus", MACHINE_TIMEZONE_NAME)
    MACHINE_TIMEZONE = ZoneInfo("America/Manaus")


def _utcnow() -> datetime:
    """Retorna horário local da fábrica sem tzinfo, compatível com DateTime do MySQL.

    O nome foi mantido por compatibilidade interna, mas o controle de máquina
    trabalha no fuso configurado em TIMEZONE (padrão America/Manaus).
    """
    return datetime.now(MACHINE_TIMEZONE).replace(tzinfo=None)


def _normalize_machine_datetime(value: Optional[datetime]) -> datetime:
    """Normaliza timestamps recebidos para o horário local ingênuo do MySQL."""
    if value is None:
        return _utcnow()
    if value.tzinfo is not None:
        return value.astimezone(MACHINE_TIMEZONE).replace(tzinfo=None)
    return value


def _normalize_result(value: Optional[str], field_name: str = "resultado") -> str:
    normalized = str(value or "").strip().upper()
    if normalized not in VALID_RESULTS:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} deve ser APROVADO ou REPROVADO",
        )
    return normalized


def _normalize_optional_result(value: Optional[str]) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    return _normalize_result(value)


def _normalize_line_status(value: Optional[str]) -> str:
    normalized = str(value or "ONLINE").strip().upper()
    return normalized if normalized in VALID_LINE_STATUS else "ONLINE"


def _normalize_camera_status(
    value: Optional[str],
    line_status: str = "ONLINE",
) -> str:
    normalized = str(value or "").strip().upper()
    if normalized in VALID_CAMERA_STATUS:
        return normalized
    return "ONLINE" if line_status == "ONLINE" else "OFFLINE"


def _is_online(last_seen: Optional[datetime], status: str = "ONLINE") -> bool:
    """Considera online somente uma instância com heartbeat recente.

    O TuboVision envia heartbeat normalmente a cada ~5 s. Usar uma janela de
    tolerância evita que uma instância antiga/crashada continue aparecendo como
    online para sempre, ao mesmo tempo em que suporta pequenas oscilações locais.
    """
    if last_seen is None:
        return False

    if str(status or "").strip().upper() != "ONLINE":
        return False

    try:
        age_seconds = max(0.0, (_utcnow() - last_seen).total_seconds())
    except Exception:
        return False

    return age_seconds <= float(ACTIVE_TIMEOUT_SECONDS)


def _load_instances_config() -> list[dict]:
    """Carrega instâncias cadastradas no ai_module/configs/instances.yaml."""
    if yaml is None:
        logger.warning(
            "PyYAML não disponível; não foi possível carregar instances.yaml"
        )
        return []

    root = Path(__file__).resolve().parents[1]
    instances_path = root / "ai_module" / "configs" / "instances.yaml"

    if not instances_path.exists():
        logger.warning("Arquivo de instâncias não encontrado: %s", instances_path)
        return []

    try:
        raw = yaml.safe_load(instances_path.read_text(encoding="utf-8")) or {}
        instances = raw.get("instances") or []
        return [
            item
            for item in instances
            if isinstance(item, dict) and item.get("id")
        ]
    except Exception as exc:
        logger.warning(
            "Falha ao ler instâncias em %s: %s",
            instances_path,
            exc,
        )
        return []


def _configured_instance_ids(active_only: bool = False) -> set[str]:
    instances = _load_instances_config()
    if active_only:
        return {
            str(item["id"])
            for item in instances
            if bool(item.get("active"))
        }
    return {str(item["id"]) for item in instances}


def _parse_date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="date deve estar no formato YYYY-MM-DD",
        ) from exc


def _date_bounds(date_str: str) -> tuple[datetime, datetime]:
    selected_date = _parse_date(date_str)
    start = datetime.combine(selected_date, datetime.min.time())
    return start, start + timedelta(days=1)


def _decode_available_models(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
    except Exception:
        pass
    return []


def _inspection_to_out(row: Inspection) -> InspectionOut:
    return InspectionOut.model_validate(row)


def _runtime_to_dict(row: LineRuntimeStatus) -> dict:
    online = _is_online(row.updated_at, row.status)
    status = row.status if online else "OFFLINE"

    return {
        "id": row.id,
        "instance_id": row.instance_id,
        "line_number": row.line_number,
        "line_name": row.line_name,
        "side": row.side,
        "status": status,
        "online": online,
        "active_model": row.active_model,
        "available_models": _decode_available_models(
            row.available_models_json
        ),
        "camera_status": (
            row.camera_status if online else "OFFLINE"
        ),
        "camera_id": row.camera_id,
        "camera_index": row.camera_index,
        "camera_fps": row.camera_fps,
        "last_frame_at": row.last_frame_at,
        "reconnect_count": int(row.reconnect_count or 0),
        "camera_backend": row.camera_backend,
        "camera_frame_age_sec": row.camera_frame_age_sec,
        "camera_capture_fps": row.camera_capture_fps,
        "camera_preview_fps": row.camera_preview_fps,
        "camera_buffer_len": row.camera_buffer_len,
        "camera_dropped_frames": row.camera_dropped_frames,
        "camera_read_failure_count": row.camera_read_failure_count,
        "camera_consecutive_failures": row.camera_consecutive_failures,
        "camera_last_read_elapsed_ms": row.camera_last_read_elapsed_ms,
        "camera_average_read_elapsed_ms": row.camera_average_read_elapsed_ms,
        "camera_recovery_attempts": row.camera_recovery_attempts,
        "camera_recovery_failure_count": row.camera_recovery_failure_count,
        "camera_last_recovery_ts": row.camera_last_recovery_ts,
        "camera_last_open_error": row.camera_last_open_error,
        "camera_status_reason": row.camera_status_reason,
        "last_inspection_at": row.last_inspection_at,
        "operator_id": row.operator_id,
        "operator_name": row.operator_name,
        "machine_ip": row.machine_ip,
        "started_at": row.started_at,
        "updated_at": row.updated_at,
    }


def _apply_dashboard_filters(
    query,
    *,
    start: datetime,
    end: datetime,
    turno: Optional[str] = None,
    instance_id: Optional[str] = None,
    model: Optional[str] = None,
    side: Optional[str] = None,
):
    query = query.filter(
        Inspection.timestamp_fim >= start,
        Inspection.timestamp_fim < end,
    )

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        query = query.filter(Inspection.turno == str(turno))

    if instance_id:
        query = query.filter(Inspection.instance_id == instance_id)

    if model:
        query = query.filter(Inspection.model_name == model)

    if side:
        query = query.filter(Inspection.side == side)

    return query


def calcular_resultado_consolidado(
    flow_result: Optional[str],
    capilar_result: Optional[str],
) -> str:
    """
    Mantém o resultado combinado para integrações legadas.

    O dashboard TuboVision usa o resultado visual como KPI principal. O
    resultado consolidado continua disponível para fluxos que também utilizam
    o teste de vazão.
    """
    if flow_result == "APROVADO" and capilar_result == "APROVADO":
        return "APROVADO"
    if flow_result is not None and capilar_result is not None:
        return "REPROVADO"
    return "PENDENTE"


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/inspections", response_model=list[InspectionOut])
def list_inspections(
    instance_id: Optional[str] = Query(
        default=None,
        description="Filtrar por instância específica",
    ),
    model: Optional[str] = Query(
        default=None,
        description="Filtrar pelo modelo produzido",
    ),
    side: Optional[str] = Query(
        default=None,
        description="Filtrar pelo lado produtivo",
    ),
    limit: int = Query(default=50, ge=1, le=500),
    since_hours: Optional[int] = Query(default=24, ge=1, le=720),
    configured_only: bool = Query(default=False),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    query = db.query(Inspection)

    if instance_id:
        query = query.filter(Inspection.instance_id == instance_id)
    if model:
        query = query.filter(Inspection.model_name == model)
    if side:
        query = query.filter(Inspection.side == side)

    if since_hours is not None:
        since_dt = _utcnow() - timedelta(hours=since_hours)
        query = query.filter(Inspection.timestamp_fim >= since_dt)

    if configured_only and not instance_id:
        allowed_ids = _configured_instance_ids(active_only=active_only)
        if not allowed_ids:
            return []
        query = query.filter(Inspection.instance_id.in_(allowed_ids))

    rows = (
        query
        .order_by(Inspection.timestamp_fim.desc(), Inspection.id.desc())
        .limit(limit)
        .all()
    )
    return [_inspection_to_out(row) for row in rows]


@router.get('/inspection-pages')
def inspection_pages(
    date_str: str = Query(..., alias='date'),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    model: Optional[str] = None,
    side: Optional[str] = None,
    turno: Optional[str] = None,
    reset_after: Optional[datetime] = None,
    result: Optional[str] = None,
    db: Session = Depends(get_db),
):
    day = _parse_date(date_str)
    start = datetime.combine(day, datetime.min.time())
    query = _apply_dashboard_filters(db.query(Inspection), start=start,
        end=start + timedelta(days=1), model=model, side=side, turno=turno)
    if result:
        if result not in ('APROVADO', 'REPROVADO'):
            raise HTTPException(400, 'Resultado deve ser APROVADO ou REPROVADO.')
        query = query.filter(func.coalesce(func.nullif(Inspection.capilar_result, ''), Inspection.resultado) == result)
    if reset_after is not None:
        if reset_after.tzinfo is not None:
            reset_after = reset_after.astimezone(ZoneInfo('America/Manaus')).replace(tzinfo=None)
        query = query.filter(Inspection.timestamp_fim > reset_after)
    total = query.count()
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    sides = []
    for label in ('A', 'B'):
        subset = query.filter(Inspection.side == label)
        latest = subset.order_by(Inspection.timestamp_fim.desc(), Inspection.id.desc()).first()
        if latest is not None:
            ahead = query.filter(or_(Inspection.timestamp_fim > latest.timestamp_fim,
                and_(Inspection.timestamp_fim == latest.timestamp_fim, Inspection.id > latest.id))).count()
            sides.append({'side': label, 'total': subset.count(), 'latest': latest.timestamp_fim,
                          'first_page': ahead // page_size + 1})
    rows = query.order_by(Inspection.timestamp_fim.desc(), Inspection.id.desc()).offset((page-1)*page_size).limit(page_size).all()
    return {'items': [_inspection_to_out(row) for row in rows], 'total': total, 'page': page, 'pages': pages, 'sides': sides}


@router.post("/inspections", response_model=InspectionOut)
def create_inspection(
    payload: InspectionIn,
    instance_id: str = Query(
        default="default",
        description="ID da instância UI",
    ),
    db: Session = Depends(get_db),
):
    resultado = _normalize_result(payload.resultado)
    capilar_result = (
        _normalize_optional_result(payload.capilar_result)
        or resultado
    )
    flow_result = _normalize_optional_result(payload.flow_result)

    motivos_json = (
        json.dumps(payload.motivos, ensure_ascii=False)
        if payload.motivos is not None
        else None
    )

    final_instance_id = (
        instance_id
        if instance_id != "default"
        else (payload.instance_id or "default")
    )

    # Idempotência: uma inspeção física é identificada pelo par
    # (instance_id, item_id). Se o cliente perder a resposta HTTP e reenviar o
    # mesmo payload pela fila offline, retornamos o registro já persistido em vez
    # de criar uma segunda peça no MySQL/dashboard.
    item_key = str(payload.item_id or "").strip()
    lock = _inspection_lock(final_instance_id, item_key)

    with lock:
        existing = (
            db.query(Inspection)
            .filter(
                Inspection.instance_id == final_instance_id,
                Inspection.item_id == item_key,
            )
            .order_by(Inspection.id.asc())
            .first()
        )
        if existing is not None:
            logger.info(
                "Reenvio idempotente ignorado: id=%s item=%s instância=%s",
                existing.id,
                existing.item_id,
                existing.instance_id,
            )
            return _inspection_to_out(existing)

        row = Inspection(
            item_id=item_key,
            track_id=payload.track_id,
            timestamp_fim=payload.timestamp_fim,
            turno=str(payload.turno),
            resultado=resultado,
            capilar_result=capilar_result,
            flow_result=flow_result,
            confidence=payload.confidence,
            inspection_duration_ms=payload.inspection_duration_ms,
            motivos_json=motivos_json,
            failure_category=payload.failure_category,
            failure_reason=payload.failure_reason,
            model_name=payload.model_name,
            model_version=payload.model_version,
            instance_id=final_instance_id,
            line_number=payload.line_number,
            line_name=payload.line_name,
            side=payload.side,
            camera_id=payload.camera_id,
            camera_index=payload.camera_index,
            operator_id=payload.operator_id,
            operator_name=payload.operator_name,
            machine_ip=payload.machine_ip,
            evidence_path=payload.evidence_path,
            source_mode=(payload.source_mode or "OFFLINE").strip().upper(),
            image_data=payload.image_data,
        )

        db.add(row)

        runtime = (
            db.query(LineRuntimeStatus)
            .filter(LineRuntimeStatus.instance_id == final_instance_id)
            .first()
        )
        if runtime is not None:
            runtime.last_inspection_at = payload.timestamp_fim
            if payload.model_name:
                runtime.active_model = payload.model_name
            if payload.line_number is not None:
                runtime.line_number = payload.line_number
            if payload.line_name:
                runtime.line_name = payload.line_name
            if payload.side:
                runtime.side = payload.side
            if payload.camera_id:
                runtime.camera_id = payload.camera_id
            if payload.camera_index is not None:
                runtime.camera_index = payload.camera_index
            if payload.operator_id:
                runtime.operator_id = payload.operator_id
            if payload.operator_name:
                runtime.operator_name = payload.operator_name
            if payload.machine_ip:
                runtime.machine_ip = payload.machine_ip
            runtime.updated_at = _utcnow()

        db.commit()
        db.refresh(row)

    logger.info(
        "Inspeção gravada: id=%s item=%s resultado=%s instância=%s modelo=%s",
        row.id,
        row.item_id,
        row.resultado,
        row.instance_id,
        row.model_name,
    )

    resultado_final = calcular_resultado_consolidado(
        row.flow_result,
        row.capilar_result,
    )

    from .ws_manager import manager as ws_manager

    ws_payload = {
        "type": "new_inspection",
        "id": row.id,
        "item_id": row.item_id,
        "resultado": row.resultado,
        "capilar_result": row.capilar_result,
        "flow_result": row.flow_result or "PENDENTE",
        "resultado_final": resultado_final,
        "confidence": row.confidence,
        "inspection_duration_ms": row.inspection_duration_ms,
        "timestamp_fim": row.timestamp_fim.isoformat(),
        "instance_id": row.instance_id,
        "line_number": row.line_number,
        "line_name": row.line_name,
        "side": row.side,
        "model_name": row.model_name,
        "failure_category": row.failure_category,
        "failure_reason": row.failure_reason,
        "evidence_path": row.evidence_path,
    }

    ws_manager.broadcast_to_room_sync(final_instance_id, ws_payload)
    ws_manager.broadcast_global_sync(
        {
            **ws_payload,
            "type": "inspection_consolidated",
            "linha_origem": final_instance_id,
            "teste_vazao": row.flow_result or "PENDENTE",
            "teste_capilar": row.capilar_result or "PENDENTE",
        }
    )

    # O encaminhamento ao middleware é compatibilidade/fluxo secundário. Ele não
    # pode atrasar a confirmação da inspeção nem o WebSocket da dashboard.
    committed_id = row.id
    def _forward_in_background() -> None:
        try:
            from .forward_to_backend_middleware import (
                forward_inspection_to_backend_middleware,
            )

            forward_inspection_to_backend_middleware(payload, committed_id)
        except Exception as exc:
            logger.warning(
                "Falha leve ao encaminhar inspeção ao middleware: %s",
                exc,
            )

    threading.Thread(
        target=_forward_in_background,
        daemon=True,
        name=f"middleware-forward-inspection-{row.id}",
    ).start()

    return _inspection_to_out(row)



@router.patch(
    "/inspections/flow-result",
    response_model=InspectionOut,
)
def update_flow_result(
    payload: FlowResultUpdate,
    db: Session = Depends(get_db),
):
    resultado = _normalize_result(payload.resultado)

    query = db.query(Inspection).filter(Inspection.flow_result.is_(None))
    if payload.instance_id:
        query = query.filter(
            Inspection.instance_id == payload.instance_id
        )

    row = query.order_by(
        Inspection.timestamp_fim.asc(),
        Inspection.id.asc(),
    ).first()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Nenhuma inspeção pendente de resultado de vazão",
        )

    row.flow_result = resultado
    db.commit()
    db.refresh(row)

    resultado_final = calcular_resultado_consolidado(
        row.flow_result,
        row.capilar_result,
    )

    from .ws_manager import manager as ws_manager

    ws_payload = {
        "type": "inspection_updated",
        "id": row.id,
        "item_id": row.item_id,
        "instance_id": row.instance_id,
        "linha_origem": row.instance_id,
        "flow_result": row.flow_result,
        "capilar_result": row.capilar_result or "PENDENTE",
        "resultado_final": resultado_final,
        "timestamp_fim": row.timestamp_fim.isoformat(),
    }

    if row.instance_id:
        ws_manager.broadcast_to_room_sync(row.instance_id, ws_payload)
    ws_manager.broadcast_global_sync(ws_payload)

    return _inspection_to_out(row)


@router.patch(
    "/inspections/capilar-result",
    response_model=InspectionOut,
)
def update_capilar_result(
    payload: CapilarResultUpdate,
    db: Session = Depends(get_db),
):
    resultado = _normalize_result(payload.resultado)

    query = db.query(Inspection).filter(
        Inspection.capilar_result.is_(None)
    )
    if payload.instance_id:
        query = query.filter(
            Inspection.instance_id == payload.instance_id
        )

    row = query.order_by(
        Inspection.timestamp_fim.asc(),
        Inspection.id.asc(),
    ).first()

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Nenhuma inspeção pendente de resultado capilar",
        )

    row.capilar_result = resultado
    row.resultado = resultado
    db.commit()
    db.refresh(row)

    resultado_final = calcular_resultado_consolidado(
        row.flow_result,
        row.capilar_result,
    )

    from .ws_manager import manager as ws_manager

    ws_payload = {
        "type": "inspection_updated",
        "id": row.id,
        "item_id": row.item_id,
        "instance_id": row.instance_id,
        "linha_origem": row.instance_id,
        "flow_result": row.flow_result or "PENDENTE",
        "capilar_result": row.capilar_result,
        "teste_vazao": row.flow_result or "PENDENTE",
        "teste_capilar": row.capilar_result,
        "resultado_final": resultado_final,
        "timestamp_fim": row.timestamp_fim.isoformat(),
    }

    if row.instance_id:
        ws_manager.broadcast_to_room_sync(row.instance_id, ws_payload)
    ws_manager.broadcast_global_sync(ws_payload)

    return _inspection_to_out(row)


@router.get("/dashboard/summary", response_model=SummaryOut)
def dashboard_summary(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(...),
    instance_id: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    side: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """
    Resumo oficial do TuboVision consultado pela View SQL consolidada.

    Os indicadores principais consideram somente o resultado visual. O teste de
    vazão permanece disponível em endpoints de compatibilidade.
    """
    selected_date = _parse_date(date_str)

    clauses = ["data_inspecao = :data_inspecao"]
    params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        clauses.append("turno = :turno")
        params["turno"] = str(turno)

    if instance_id:
        clauses.append("instance_id = :instance_id")
        params["instance_id"] = instance_id

    if model:
        clauses.append("modelo = :modelo")
        params["modelo"] = model

    if side:
        clauses.append("lado = :lado")
        params["lado"] = side

    statement = dashboard_sql(db,
        f"""
        SELECT
            COALESCE(SUM(total_aprovado), 0) AS aprovado,
            COALESCE(SUM(total_reprovado), 0) AS reprovado
        FROM vw_dashboard_resumo_inspecoes
        WHERE {' AND '.join(clauses)}
        """
    )

    row = db.execute(statement, params).mappings().one()
    aprovado = int(row["aprovado"] or 0)
    reprovado = int(row["reprovado"] or 0)
    total = aprovado + reprovado
    eficiencia = aprovado / total * 100.0 if total else 0.0

    return SummaryOut(
        date=date_str,
        turno=str(turno),
        aprovado=aprovado,
        reprovado=reprovado,
        total=total,
        eficiencia=round(eficiencia, 2),
    )


@router.get("/dashboard/hourly", response_model=list[HourlyPoint])
def dashboard_hourly(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(...),
    instance_id: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    side: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Produção horária consolidada pela View SQL da dashboard."""
    selected_date = _parse_date(date_str)

    clauses = ["data_inspecao = :data_inspecao"]
    params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        clauses.append("turno = :turno")
        params["turno"] = str(turno)

    if instance_id:
        clauses.append("instance_id = :instance_id")
        params["instance_id"] = instance_id

    if model:
        clauses.append("modelo = :modelo")
        params["modelo"] = model

    if side:
        clauses.append("lado = :lado")
        params["lado"] = side

    statement = dashboard_sql(db,
        f"""
        SELECT
            hora,
            COALESCE(SUM(total_aprovado), 0) AS aprovado,
            COALESCE(SUM(total_reprovado), 0) AS reprovado
        FROM vw_dashboard_producao_horaria
        WHERE {' AND '.join(clauses)}
        GROUP BY hora
        ORDER BY hora
        """
    )

    rows = db.execute(statement, params).mappings().all()

    output: list[HourlyPoint] = []
    for row in rows:
        aprovado = int(row["aprovado"] or 0)
        reprovado = int(row["reprovado"] or 0)
        total = aprovado + reprovado
        eficiencia = aprovado / total * 100.0 if total else 0.0

        output.append(
            HourlyPoint(
                hora=str(row["hora"]),
                aprovado=aprovado,
                reprovado=reprovado,
                total=total,
                eficiencia=round(eficiencia, 2),
            )
        )

    return output


@router.post(
    "/instances/heartbeat",
    response_model=InstanceHeartbeatOut,
)
@router.post(
    "/runtime/heartbeat",
    response_model=InstanceHeartbeatOut,
)
def instance_heartbeat(
    payload: InstanceHeartbeatIn,
    db: Session = Depends(get_db),
):
    """Registra e persiste o estado operacional de uma linha."""
    now = _utcnow()
    instance_id = payload.instance_id.strip()
    name = (
        payload.line_name
        or payload.name
        or instance_id
    ).strip()
    line_number = int(payload.line_number or 1)
    line_status = _normalize_line_status(payload.status)
    camera_status = _normalize_camera_status(
        payload.camera_status,
        line_status,
    )

    active_model = (
        payload.active_model
        or payload.modelo_ativo
        or payload.selected_model
        or None
    )

    available_models = (
        payload.available_models
        or payload.modelos_disponiveis
        or []
    )

    runtime = (
        db.query(LineRuntimeStatus)
        .filter(LineRuntimeStatus.instance_id == instance_id)
        .first()
    )

    if runtime is None:
        runtime = LineRuntimeStatus(
            instance_id=instance_id,
            started_at=payload.started_at or now,
        )
        db.add(runtime)

    runtime.line_number = line_number
    runtime.line_name = name
    runtime.side = payload.side
    runtime.status = line_status
    runtime.active_model = active_model
    runtime.available_models_json = json.dumps(
        available_models,
        ensure_ascii=False,
    )
    runtime.camera_status = camera_status
    runtime.camera_id = payload.camera_id
    runtime.camera_index = payload.camera_index
    runtime.camera_fps = payload.camera_fps
    runtime.last_frame_at = payload.last_frame_at
    runtime.reconnect_count = int(payload.reconnect_count or 0)
    runtime.camera_backend = payload.camera_backend
    runtime.camera_frame_age_sec = payload.camera_frame_age_sec
    runtime.camera_capture_fps = payload.camera_capture_fps
    runtime.camera_preview_fps = payload.camera_preview_fps
    runtime.camera_buffer_len = payload.camera_buffer_len
    runtime.camera_dropped_frames = payload.camera_dropped_frames
    runtime.camera_read_failure_count = payload.camera_read_failure_count
    runtime.camera_consecutive_failures = payload.camera_consecutive_failures
    runtime.camera_last_read_elapsed_ms = payload.camera_last_read_elapsed_ms
    runtime.camera_average_read_elapsed_ms = (
        payload.camera_average_read_elapsed_ms
    )
    runtime.camera_recovery_attempts = payload.camera_recovery_attempts
    runtime.camera_recovery_failure_count = (
        payload.camera_recovery_failure_count
    )
    runtime.camera_last_recovery_ts = payload.camera_last_recovery_ts
    runtime.camera_last_open_error = payload.camera_last_open_error
    runtime.camera_status_reason = payload.camera_status_reason
    runtime.last_inspection_at = payload.last_inspection_at
    runtime.operator_id = payload.operator_id
    runtime.operator_name = payload.operator_name
    runtime.machine_ip = payload.machine_ip
    runtime.updated_at = now

    # Ao receber OFFLINE/PARADA explicitamente, encerra o período aberto no
    # último instante conhecido. Não cria MAQUINA_DESLIGADA e não abre outro
    # período; apenas impede que o tempo continue correndo com o app fechado.
    if line_status != "ONLINE":
        _close_open_machine_periods_for_instance(db, instance_id, now)

    db.commit()
    db.refresh(runtime)

    ACTIVE_INSTANCE_HEARTBEATS[instance_id] = {
        "instance_id": instance_id,
        "name": name,
        "line_number": line_number,
        "line_name": name,
        "side": payload.side,
        "status": line_status,
        "active_model": active_model,
        "available_models": available_models,
        "camera_status": camera_status,
        "camera_id": payload.camera_id,
        "camera_index": payload.camera_index,
        "camera_fps": payload.camera_fps,
        "last_frame_at": payload.last_frame_at,
        "reconnect_count": int(payload.reconnect_count or 0),
        "camera_backend": payload.camera_backend,
        "camera_frame_age_sec": payload.camera_frame_age_sec,
        "camera_capture_fps": payload.camera_capture_fps,
        "camera_preview_fps": payload.camera_preview_fps,
        "camera_buffer_len": payload.camera_buffer_len,
        "camera_dropped_frames": payload.camera_dropped_frames,
        "camera_read_failure_count": payload.camera_read_failure_count,
        "camera_consecutive_failures": payload.camera_consecutive_failures,
        "camera_last_read_elapsed_ms": payload.camera_last_read_elapsed_ms,
        "camera_average_read_elapsed_ms": (
            payload.camera_average_read_elapsed_ms
        ),
        "camera_recovery_attempts": payload.camera_recovery_attempts,
        "camera_recovery_failure_count": (
            payload.camera_recovery_failure_count
        ),
        "camera_last_recovery_ts": payload.camera_last_recovery_ts,
        "camera_last_open_error": payload.camera_last_open_error,
        "camera_status_reason": payload.camera_status_reason,
        "last_inspection_at": payload.last_inspection_at,
        "operator_id": payload.operator_id,
        "operator_name": payload.operator_name,
        "machine_ip": payload.machine_ip,
        "started_at": runtime.started_at,
        "last_seen": now,
    }

    return InstanceHeartbeatOut(
        instance_id=instance_id,
        name=name,
        line_number=line_number,
        line_name=name,
        side=payload.side,
        status=line_status,
        online=_is_online(now, line_status),
        active_model=active_model,
        available_models=available_models,
        camera_status=camera_status,
        camera_id=payload.camera_id,
        camera_index=payload.camera_index,
        camera_fps=payload.camera_fps,
        last_frame_at=payload.last_frame_at,
        reconnect_count=int(payload.reconnect_count or 0),
        camera_backend=payload.camera_backend,
        camera_frame_age_sec=payload.camera_frame_age_sec,
        camera_capture_fps=payload.camera_capture_fps,
        camera_preview_fps=payload.camera_preview_fps,
        camera_buffer_len=payload.camera_buffer_len,
        camera_dropped_frames=payload.camera_dropped_frames,
        camera_read_failure_count=payload.camera_read_failure_count,
        camera_consecutive_failures=payload.camera_consecutive_failures,
        camera_last_read_elapsed_ms=payload.camera_last_read_elapsed_ms,
        camera_average_read_elapsed_ms=(
            payload.camera_average_read_elapsed_ms
        ),
        camera_recovery_attempts=payload.camera_recovery_attempts,
        camera_recovery_failure_count=(
            payload.camera_recovery_failure_count
        ),
        camera_last_recovery_ts=payload.camera_last_recovery_ts,
        camera_last_open_error=payload.camera_last_open_error,
        camera_status_reason=payload.camera_status_reason,
        last_inspection_at=payload.last_inspection_at,
        operator_id=payload.operator_id,
        operator_name=payload.operator_name,
        machine_ip=payload.machine_ip,
        started_at=runtime.started_at,
        last_seen=now,
        updated_at=runtime.updated_at,
    )


@router.get(
    "/runtime/lines",
    response_model=list[LineRuntimeStatusOut],
)
def list_runtime_lines(db: Session = Depends(get_db)):
    rows = (
        db.query(LineRuntimeStatus)
        .order_by(
            LineRuntimeStatus.line_number.asc(),
            LineRuntimeStatus.instance_id.asc(),
        )
        .all()
    )
    return [_runtime_to_dict(row) for row in rows]


@router.get("/active-instances")
def list_active_instances(db: Session = Depends(get_db)):
    rows = db.query(LineRuntimeStatus).all()
    instances = []

    for row in rows:
        item = _runtime_to_dict(row)
        if not item["online"]:
            continue

        count = (
            db.query(func.count(Inspection.id))
            .filter(Inspection.instance_id == row.instance_id)
            .scalar()
        )

        instances.append(
            {
                **item,
                "name": row.line_name or row.instance_id,
                "active": True,
                "last_seen": row.updated_at,
                "total_inspections": int(count or 0),
            }
        )

    instances.sort(
        key=lambda item: (
            item.get("line_number") or 999,
            item["instance_id"],
        )
    )

    return {
        "instances": instances,
        "total_count": len(instances),
    }


@router.get("/instances")
def list_instances(db: Session = Depends(get_db)):
    configured = _load_instances_config()
    by_id: dict[str, dict] = {}

    for item in configured:
        instance_id = str(item.get("id"))
        by_id[instance_id] = {
            "instance_id": instance_id,
            "name": item.get("name") or instance_id,
            "created_at": item.get("created_at"),
            "active": bool(item.get("active", True)),
            "online": False,
            "line_number": int(item.get("line_number") or 1),
        }

    runtime_rows = db.query(LineRuntimeStatus).all()
    for runtime in runtime_rows:
        runtime_data = _runtime_to_dict(runtime)
        item = by_id.setdefault(
            runtime.instance_id,
            {
                "instance_id": runtime.instance_id,
                "name": runtime.line_name or runtime.instance_id,
                "created_at": runtime.started_at,
                "active": True,
                "line_number": runtime.line_number or 1,
            },
        )
        item.update(runtime_data)
        item["name"] = runtime.line_name or runtime.instance_id
        item["last_seen"] = runtime.updated_at

    result = []
    for instance_id, item in by_id.items():
        count = (
            db.query(func.count(Inspection.id))
            .filter(Inspection.instance_id == instance_id)
            .scalar()
        )
        last_inspection = (
            db.query(Inspection.timestamp_fim)
            .filter(Inspection.instance_id == instance_id)
            .order_by(Inspection.timestamp_fim.desc())
            .first()
        )

        item["total_inspections"] = int(count or 0)
        item["last_update"] = (
            last_inspection[0] if last_inspection else None
        )
        result.append(item)

    result.sort(
        key=lambda item: (
            not bool(item.get("online")),
            item.get("line_number") or 999,
            item.get("name") or item["instance_id"],
        )
    )

    return {
        "instances": result,
        "total_count": len(result),
    }


@router.get("/dashboard/operational")
def dashboard_operational(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    instance_id: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    side: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Painel operacional consolidado pelas Views SQL oficiais."""
    selected_date = _parse_date(date_str)

    clauses = ["data_inspecao = :data_inspecao"]
    params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        clauses.append("turno = :turno")
        params["turno"] = str(turno)

    if instance_id:
        clauses.append("instance_id = :instance_id")
        params["instance_id"] = instance_id

    if model:
        clauses.append("modelo = :modelo")
        params["modelo"] = model

    if side:
        clauses.append("lado = :lado")
        params["lado"] = side

    summary_statement = dashboard_sql(db,
        f"""
        SELECT
            COALESCE(SUM(total_testado), 0) AS total,
            COALESCE(SUM(total_aprovado), 0) AS ok,
            COALESCE(SUM(total_reprovado), 0) AS ng,
            COALESCE(
                SUM(
                    CASE
                        WHEN confianca_media_percentual IS NOT NULL
                        THEN confianca_media_percentual * total_testado
                        ELSE 0
                    END
                ) / NULLIF(
                    SUM(
                        CASE
                            WHEN confianca_media_percentual IS NOT NULL
                            THEN total_testado
                            ELSE 0
                        END
                    ),
                    0
                ),
                0
            ) AS confidence_avg_percent,
            COALESCE(
                SUM(
                    CASE
                        WHEN tempo_medio_inspecao_ms IS NOT NULL
                        THEN tempo_medio_inspecao_ms * total_testado
                        ELSE 0
                    END
                ) / NULLIF(
                    SUM(
                        CASE
                            WHEN tempo_medio_inspecao_ms IS NOT NULL
                            THEN total_testado
                            ELSE 0
                        END
                    ),
                    0
                ),
                0
            ) AS duration_avg,
            MAX(ultima_inspecao) AS last_inspection
        FROM vw_dashboard_resumo_inspecoes
        WHERE {' AND '.join(clauses)}
        """
    )
    result = db.execute(summary_statement, params).mappings().one()

    ok = int(result["ok"] or 0)
    ng = int(result["ng"] or 0)
    total = int(result["total"] or 0)
    efficiency = ok / total * 100.0 if total else 0.0

    runtime_rows = db.query(LineRuntimeStatus).all()
    runtime = [_runtime_to_dict(row) for row in runtime_rows]
    online_lines = [item for item in runtime if item["online"]]

    latest_clauses = ["data_inspecao = :data_inspecao"]
    latest_params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        latest_clauses.append("turno = :turno")
        latest_params["turno"] = str(turno)
    if instance_id:
        latest_clauses.append("instance_id = :instance_id")
        latest_params["instance_id"] = instance_id
    if model:
        latest_clauses.append("modelo = :modelo")
        latest_params["modelo"] = model
    if side:
        latest_clauses.append("side = :side")
        latest_params["side"] = side

    latest_statement = dashboard_sql(db,
        f"""
        SELECT
            modelo,
            timestamp_fim,
            resultado,
            instance_id
        FROM vw_dashboard_ultima_inspecao
        WHERE {' AND '.join(latest_clauses)}
        ORDER BY timestamp_fim DESC, id DESC
        LIMIT 1
        """
    )
    latest = db.execute(latest_statement, latest_params).mappings().first()

    # A View de última inspeção mantém apenas a última peça global de cada
    # instância. Para filtros históricos, preserva o comportamento anterior com
    # uma busca pontual na tabela oficial quando a View não tiver correspondência.
    if latest is None and total > 0:
        start, end = _date_bounds(date_str)
        latest_query = db.query(Inspection)
        latest_query = _apply_dashboard_filters(
            latest_query,
            start=start,
            end=end,
            turno=turno,
            instance_id=instance_id,
            model=model,
            side=side,
        )
        latest_row = (
            latest_query
            .order_by(Inspection.timestamp_fim.desc(), Inspection.id.desc())
            .first()
        )
        if latest_row is not None:
            latest = {
                "modelo": latest_row.model_name,
                "timestamp_fim": latest_row.timestamp_fim,
                "resultado": latest_row.resultado,
                "instance_id": latest_row.instance_id,
            }

    return {
        "date": date_str,
        "turno": turno,
        "filters": {
            "instance_id": instance_id,
            "model": model,
            "side": side,
        },
        "kpis": {
            "total_tested": total,
            "vision_ok": ok,
            "vision_ng": ng,
            "vision_efficiency": round(efficiency, 2),
            "ok_rate": round(efficiency, 2),
            "ng_rate": round(
                ng / total * 100.0 if total else 0.0,
                2,
            ),
            "average_confidence": round(
                float(result["confidence_avg_percent"] or 0.0),
                2,
            ),
            "average_inspection_ms": round(
                float(result["duration_avg"] or 0.0),
                2,
            ),
            "online_lines": len(online_lines),
            "configured_lines": len(runtime),
        },
        "current": {
            "active_model": latest["modelo"] if latest else None,
            "last_inspection_at": (
                latest["timestamp_fim"]
                if latest
                else result["last_inspection"]
            ),
            "last_result": latest["resultado"] if latest else None,
            "last_instance_id": latest["instance_id"] if latest else None,
        },
        "lines": runtime,
    }


@router.get("/dashboard/quality")
def dashboard_quality(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    instance_id: Optional[str] = Query(default=None),
    model: Optional[str] = Query(default=None),
    side: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Indicadores de qualidade consolidados pelas Views SQL oficiais."""
    selected_date = _parse_date(date_str)

    clauses = ["data_inspecao = :data_inspecao"]
    params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        clauses.append("turno = :turno")
        params["turno"] = str(turno)
    if instance_id:
        clauses.append("instance_id = :instance_id")
        params["instance_id"] = instance_id
    if model:
        clauses.append("modelo = :modelo")
        params["modelo"] = model
    if side:
        clauses.append("lado = :lado")
        params["lado"] = side

    summary_statement = dashboard_sql(db,
        f"""
        SELECT
            COALESCE(SUM(total_testado), 0) AS total,
            COALESCE(SUM(total_aprovado), 0) AS ok,
            COALESCE(SUM(total_reprovado), 0) AS ng,
            COALESCE(
                SUM(
                    CASE
                        WHEN confianca_media_percentual IS NOT NULL
                        THEN confianca_media_percentual * total_testado
                        ELSE 0
                    END
                ) / NULLIF(
                    SUM(
                        CASE
                            WHEN confianca_media_percentual IS NOT NULL
                            THEN total_testado
                            ELSE 0
                        END
                    ),
                    0
                ),
                0
            ) AS confidence_avg_percent,
            COALESCE(
                SUM(
                    CASE
                        WHEN tempo_medio_inspecao_ms IS NOT NULL
                        THEN tempo_medio_inspecao_ms * total_testado
                        ELSE 0
                    END
                ) / NULLIF(
                    SUM(
                        CASE
                            WHEN tempo_medio_inspecao_ms IS NOT NULL
                            THEN total_testado
                            ELSE 0
                        END
                    ),
                    0
                ),
                0
            ) AS duration_avg
        FROM vw_dashboard_resumo_inspecoes
        WHERE {' AND '.join(clauses)}
        """
    )
    summary = db.execute(summary_statement, params).mappings().one()

    total = int(summary["total"] or 0)
    ok = int(summary["ok"] or 0)
    ng = int(summary["ng"] or 0)

    failure_clauses = ["data_inspecao = :data_inspecao"]
    failure_params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        failure_clauses.append("turno = :turno")
        failure_params["turno"] = str(turno)
    if instance_id:
        failure_clauses.append("instance_id = :instance_id")
        failure_params["instance_id"] = instance_id
    if model:
        failure_clauses.append("modelo = :modelo")
        failure_params["modelo"] = model
    if side:
        failure_clauses.append("lado = :lado")
        failure_params["lado"] = side

    failure_statement = dashboard_sql(db,
        f"""
        SELECT
            CASE
                WHEN categoria_falha <> 'SEM_CATEGORIA'
                    THEN categoria_falha
                WHEN motivo_falha <> 'SEM_MOTIVO_INFORMADO'
                    THEN motivo_falha
                ELSE 'NAO_CLASSIFICADO'
            END AS reason,
            SUM(total_reprovado) AS count
        FROM vw_dashboard_motivos_reprovacao
        WHERE {' AND '.join(failure_clauses)}
        GROUP BY CASE
                WHEN categoria_falha <> 'SEM_CATEGORIA'
                    THEN categoria_falha
                WHEN motivo_falha <> 'SEM_MOTIVO_INFORMADO'
                    THEN motivo_falha
                ELSE 'NAO_CLASSIFICADO'
            END
        ORDER BY count DESC, reason
        """
    )
    failure_rows = db.execute(
        failure_statement,
        failure_params,
    ).mappings().all()

    ranking_statement = dashboard_sql(db,
        f"""
        SELECT
            modelo,
            COALESCE(SUM(total_testado), 0) AS total,
            COALESCE(SUM(total_aprovado), 0) AS ok,
            COALESCE(SUM(total_reprovado), 0) AS ng
        FROM vw_dashboard_resumo_inspecoes
        WHERE {' AND '.join(clauses)}
        GROUP BY modelo
        ORDER BY
            (1.0 * COALESCE(SUM(total_reprovado), 0) / NULLIF(SUM(total_testado), 0)) DESC,
            ng DESC,
            modelo
        """
    )
    ranking_rows = db.execute(ranking_statement, params).mappings().all()

    model_ranking = []
    for row in ranking_rows:
        model_total = int(row["total"] or 0)
        model_ok = int(row["ok"] or 0)
        model_ng = int(row["ng"] or 0)
        model_ranking.append(
            {
                "model": row["modelo"] or "SEM_MODELO",
                "total": model_total,
                "ok": model_ok,
                "ng": model_ng,
                "efficiency": round(
                    model_ok / model_total * 100.0
                    if model_total
                    else 0.0,
                    2,
                ),
                "ng_rate": round(
                    model_ng / model_total * 100.0
                    if model_total
                    else 0.0,
                    2,
                ),
            }
        )

    return {
        "date": date_str,
        "turno": turno,
        "kpis": {
            "total_tested": total,
            "vision_ok": ok,
            "vision_ng": ng,
            "fpy_visual": round(
                ok / total * 100.0 if total else 0.0,
                2,
            ),
            "ok_rate": round(
                ok / total * 100.0 if total else 0.0,
                2,
            ),
            "ng_rate": round(
                ng / total * 100.0 if total else 0.0,
                2,
            ),
            "average_confidence": round(
                float(summary["confidence_avg_percent"] or 0.0),
                2,
            ),
            "average_inspection_ms": round(
                float(summary["duration_avg"] or 0.0),
                2,
            ),
        },
        "failure_reasons": [
            {
                "reason": row["reason"],
                "count": int(row["count"] or 0),
            }
            for row in failure_rows
        ],
        "model_ranking": model_ranking,
    }


@router.get("/dashboard/model-ranking")
def dashboard_model_ranking(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    db: Session = Depends(get_db),
):
    quality = dashboard_quality(
        date_str=date_str,
        turno=turno,
        instance_id=None,
        model=None,
        side=None,
        db=db,
    )
    return {"models": quality["model_ranking"]}


@router.get("/dashboard/failure-reasons")
def dashboard_failure_reasons(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    db: Session = Depends(get_db),
):
    quality = dashboard_quality(
        date_str=date_str,
        turno=turno,
        instance_id=None,
        model=None,
        side=None,
        db=db,
    )
    return {"failure_reasons": quality["failure_reasons"]}


@router.get("/dashboard/line-comparison")
def dashboard_line_comparison(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    db: Session = Depends(get_db),
):
    """Comparação por lado consolidada pela View SQL oficial."""
    selected_date = _parse_date(date_str)
    clauses = ["data_inspecao = :data_inspecao"]
    params: dict[str, object] = {"data_inspecao": selected_date}

    if turno and str(turno).strip().lower() not in {"todos", "all", "*"}:
        clauses.append("turno = :turno")
        params["turno"] = str(turno)

    statement = dashboard_sql(db,
        f"""
        SELECT
            lado AS side,
            COALESCE(SUM(total_testado), 0) AS total,
            COALESCE(SUM(total_aprovado), 0) AS ok,
            COALESCE(SUM(total_reprovado), 0) AS ng
        FROM vw_dashboard_producao_por_lado
        WHERE {' AND '.join(clauses)}
        GROUP BY lado
        ORDER BY lado
        """
    )
    rows = db.execute(statement, params).mappings().all()

    runtime_rows = (
        db.query(LineRuntimeStatus)
        .order_by(
            LineRuntimeStatus.line_number.asc(),
            LineRuntimeStatus.instance_id.asc(),
        )
        .all()
    )
    runtime_by_side = {
        str(row.side or "").strip().upper(): row
        for row in runtime_rows
        if str(row.side or "").strip()
    }

    lines = []
    for index, row in enumerate(rows, start=1):
        side = str(row["side"] or "").strip() or "SEM_LADO"
        runtime = runtime_by_side.get(side.upper())

        total = int(row["total"] or 0)
        ok = int(row["ok"] or 0)
        ng = int(row["ng"] or 0)

        lines.append(
            {
                "instance_id": (
                    runtime.instance_id
                    if runtime is not None
                    else f"lado_{side.lower()}"
                ),
                "line_number": (
                    runtime.line_number
                    if runtime is not None
                    else index
                ),
                "line_name": (
                    runtime.line_name
                    if runtime is not None
                    else f"Lado {side}"
                ),
                "side": side,
                "total": total,
                "ok": ok,
                "ng": ng,
                "efficiency": round(
                    ok / total * 100.0 if total else 0.0,
                    2,
                ),
            }
        )

    lines.sort(
        key=lambda item: (
            item.get("line_number") or 999,
            item.get("instance_id") or "",
        )
    )

    efficiencies = [
        item["efficiency"]
        for item in lines
        if item["total"] > 0
    ]
    imbalance = (
        max(efficiencies) - min(efficiencies)
        if len(efficiencies) >= 2
        else 0.0
    )

    return {
        "date": date_str,
        "turno": turno,
        "lines": lines,
        "efficiency_difference": round(imbalance, 2),
        "attention": imbalance > 20.0,
    }


@router.get("/dashboard/executive")
def dashboard_executive(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(default="todos"),
    db: Session = Depends(get_db),
):
    operational = dashboard_operational(
        date_str=date_str,
        turno=turno,
        instance_id=None,
        model=None,
        side=None,
        db=db,
    )
    quality = dashboard_quality(
        date_str=date_str,
        turno=turno,
        instance_id=None,
        model=None,
        side=None,
        db=db,
    )
    comparison = dashboard_line_comparison(
        date_str=date_str,
        turno=turno,
        db=db,
    )

    kpis = operational["kpis"]
    efficiency = float(kpis["vision_efficiency"])
    ng = int(kpis["vision_ng"])

    alerts = []
    if efficiency < 80.0 and kpis["total_tested"] > 0:
        alerts.append(
            {
                "level": "CRITICO",
                "code": "LOW_EFFICIENCY",
                "message": "Eficiência visual abaixo de 80%.",
            }
        )
    elif efficiency < 90.0 and kpis["total_tested"] > 0:
        alerts.append(
            {
                "level": "ATENCAO",
                "code": "LOW_EFFICIENCY",
                "message": "Eficiência visual abaixo de 90%.",
            }
        )

    offline_lines = [
        line
        for line in operational["lines"]
        if not line["online"]
    ]
    for line in offline_lines:
        alerts.append(
            {
                "level": "CRITICO",
                "code": "LINE_OFFLINE",
                "message": (
                    f"Linha {line['instance_id']} está offline."
                ),
            }
        )

    if comparison["attention"]:
        alerts.append(
            {
                "level": "ATENCAO",
                "code": "LINE_IMBALANCE",
                "message": (
                    "Diferença de eficiência entre linhas acima de 20%."
                ),
            }
        )

    model_ranking = quality["model_ranking"]
    critical_model = model_ranking[0] if model_ranking else None

    action = "Operação dentro dos parâmetros definidos."
    if offline_lines:
        action = "Verificar conexão das linhas offline."
    elif efficiency < 80.0:
        action = (
            "Interromper e revisar câmera, iluminação e gabarito do modelo."
        )
    elif efficiency < 90.0 or ng >= 3:
        action = (
            "Revisar os últimos NG e validar câmera, iluminação e modelo."
        )
    elif comparison["attention"]:
        action = (
            "Comparar configuração e condições entre as duas linhas."
        )

    return {
        "date": date_str,
        "turno": turno,
        "kpis": kpis,
        "critical_model": critical_model,
        "line_comparison": comparison,
        "alerts": alerts,
        "alert_count": len(alerts),
        "recommended_action": action,
    }


# ===== COMPATIBILIDADE COM O FRONTEND ATUAL =====

@router.get("/frontend/summary", response_model=dict)
def frontend_summary(
    date_str: str = Query(..., alias="date"),
    turno: str = Query(...),
    instance_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    start, end = _date_bounds(date_str)

    query = db.query(
        func.sum(
            case((Inspection.resultado == "APROVADO", 1), else_=0)
        ).label("visao_aprovado"),
        func.sum(
            case((Inspection.resultado == "REPROVADO", 1), else_=0)
        ).label("visao_reprovado"),
        func.sum(
            case((Inspection.flow_result == "APROVADO", 1), else_=0)
        ).label("vazao_aprovado"),
        func.sum(
            case((Inspection.flow_result == "REPROVADO", 1), else_=0)
        ).label("vazao_reprovado"),
        func.sum(
            case((Inspection.flow_result.is_(None), 1), else_=0)
        ).label("vazao_pendente"),
        func.sum(
            case(
                (
                    and_(
                        Inspection.resultado == "APROVADO",
                        Inspection.flow_result == "APROVADO",
                    ),
                    1,
                ),
                else_=0,
            )
        ).label("final_aprovado"),
    )

    query = _apply_dashboard_filters(
        query,
        start=start,
        end=end,
        turno=turno,
        instance_id=instance_id,
    )

    result = query.one()

    visao_aprovado = int(result.visao_aprovado or 0)
    visao_reprovado = int(result.visao_reprovado or 0)
    total_visao = visao_aprovado + visao_reprovado

    vazao_aprovado = int(result.vazao_aprovado or 0)
    vazao_reprovado = int(result.vazao_reprovado or 0)
    total_vazao = vazao_aprovado + vazao_reprovado

    active_payload = list_active_instances(db=db)
    linhas_ativas = int(active_payload.get("total_count", 0) or 0)

    return {
        "date": date_str,
        "turno": str(turno),
        "linhas_ativas": linhas_ativas,
        "visao_computacional": {
            "aprovado": visao_aprovado,
            "reprovado": visao_reprovado,
            "total": total_visao,
            "eficiencia": round(
                visao_aprovado / total_visao * 100.0
                if total_visao
                else 0.0,
                2,
            ),
        },
        "teste_vazao": {
            "aprovado": vazao_aprovado,
            "reprovado": vazao_reprovado,
            "pendente": int(result.vazao_pendente or 0),
            "total": total_vazao,
            "eficiencia": round(
                vazao_aprovado / total_vazao * 100.0
                if total_vazao
                else 0.0,
                2,
            ),
        },
        "resultado_final": {
            "aprovado": int(result.final_aprovado or 0),
            "total_processado": total_visao,
            "eficiencia_global": round(
                int(result.final_aprovado or 0)
                / total_visao
                * 100.0
                if total_visao
                else 0.0,
                2,
            ),
        },
    }


@router.get("/frontend/queue-status")
def frontend_queue_status(
    instance_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(Inspection).filter(
        Inspection.flow_result.is_(None)
    )

    if instance_id:
        query = query.filter(
            Inspection.instance_id == instance_id
        )

    pending = (
        query
        .order_by(
            Inspection.timestamp_fim.asc(),
            Inspection.id.asc(),
        )
        .limit(50)
        .all()
    )

    return {
        "total_na_fila": len(pending),
        "fila_fifo": [
            {
                "id": item.id,
                "item_id": item.item_id,
                "timestamp_fim": item.timestamp_fim.isoformat(),
                "resultado_visao": item.resultado,
                "aguardando_vazao_ha_segundos": max(
                    0,
                    int(
                        (_utcnow() - item.timestamp_fim)
                        .total_seconds()
                    ),
                ),
                "evidence_path": item.evidence_path,
            }
            for item in pending
        ],
    }


VALID_MACHINE_STATES = {
    "EM_PRODUCAO",
    "MAQUINA_PARADA",
    "EM_MANUTENCAO",
    "MAQUINA_DESLIGADA",
    "ESTADO_ELETRICO_INCONSISTENTE",
}

# O controle de tempo acompanha o estado explícito do executável. Ausência ou
# atraso de heartbeat não encerra período. Somente status OFFLINE enviado no
# fechamento real do TuboVision encerra o controle de tempo.
MACHINE_RUNTIME_TIMEOUT_SECONDS = ACTIVE_TIMEOUT_SECONDS
MACHINE_AUTO_UNJUSTIFIED_REASON_SECONDS = 60
MACHINE_AUTO_UNJUSTIFIED_REASON = "Pausa injustificada"
MACHINE_STOP_REASONS = [
    "Troca de modelo",
    "Pausa para almoço",
    "Falta de matéria-prima",
    "Setup ou ajuste da máquina",
    "Reunião",
    "Limpeza",
    "Aguardando qualidade",
    "Aguardando manutenção",
    "Pausa operacional",
    "Pausa injustificada",
    "Outro motivo",
]




def _runtime_is_live(runtime: Optional[LineRuntimeStatus], now: Optional[datetime] = None) -> bool:
    """Retorna ativo enquanto não houver desligamento explícito.

    `updated_at` não é usado para derrubar a linha: isso evita falsos OFFLINE
    durante rebuild/restart do Docker, pequenas falhas HTTP e diferenças de fuso.
    """
    if runtime is None:
        return False
    return str(runtime.status or "").strip().upper() == "ONLINE"


def _close_open_machine_periods_for_instance(
    db: Session,
    instance_id: str,
    finished_at: Optional[datetime] = None,
) -> int:
    """Encerra períodos abertos sem criar um estado de máquina desligada."""
    cutoff = finished_at or _utcnow()
    rows = (
        db.query(MachineStatePeriod)
        .filter(
            MachineStatePeriod.instance_id == instance_id,
            MachineStatePeriod.finished_at.is_(None),
        )
        .all()
    )

    changed = 0
    for row in rows:
        safe_cutoff = cutoff if cutoff >= row.started_at else row.started_at
        row.finished_at = safe_cutoff
        row.duration_seconds = max(
            0.0,
            (safe_cutoff - row.started_at).total_seconds(),
        )
        changed += 1

    return changed


def _close_stale_machine_periods(db: Session, now: Optional[datetime] = None) -> int:
    """Fecha períodos somente de instâncias marcadas explicitamente OFFLINE.

    O nome foi mantido para compatibilidade com as chamadas existentes. Falha ou
    atraso de heartbeat não encerra mais nenhum período.
    """
    now = now or _utcnow()
    open_rows = (
        db.query(MachineStatePeriod)
        .filter(MachineStatePeriod.finished_at.is_(None))
        .all()
    )
    if not open_rows:
        return 0

    instance_ids = {row.instance_id for row in open_rows}
    runtimes = (
        db.query(LineRuntimeStatus)
        .filter(LineRuntimeStatus.instance_id.in_(instance_ids))
        .all()
    )
    runtime_by_id = {row.instance_id: row for row in runtimes}

    changed = 0
    for period in open_rows:
        runtime = runtime_by_id.get(period.instance_id)
        if _runtime_is_live(runtime, now):
            continue

        # Este bloco só é alcançado após status OFFLINE explícito. O horário do
        # último update representa o momento em que o fechamento foi recebido.
        cutoff = runtime.updated_at if runtime and runtime.updated_at else period.started_at
        if cutoff < period.started_at:
            cutoff = period.started_at

        period.finished_at = cutoff
        period.duration_seconds = max(
            0.0,
            (cutoff - period.started_at).total_seconds(),
        )
        changed += 1

    if changed:
        db.commit()

    return changed




def apply_automatic_unjustified_stop_reasons(
    db: Session,
    now: Optional[datetime] = None,
) -> list[MachineStatePeriod]:
    """Define automaticamente pausa injustificada após 60 s sem justificativa.

    A rotina altera somente períodos de MAQUINA_PARADA ainda pendentes. Ela não
    cria períodos, não reconstrói eventos offline e não depende da dashboard
    estar aberta.
    """
    now = now or _utcnow()
    cutoff = now - timedelta(seconds=MACHINE_AUTO_UNJUSTIFIED_REASON_SECONDS)

    rows = (
        db.query(MachineStatePeriod)
        .filter(
            MachineStatePeriod.state == "MAQUINA_PARADA",
            MachineStatePeriod.reason_pending == True,
            MachineStatePeriod.stop_reason.is_(None),
            MachineStatePeriod.started_at <= cutoff,
        )
        .all()
    )

    if not rows:
        return []

    for row in rows:
        row.stop_reason = MACHINE_AUTO_UNJUSTIFIED_REASON
        row.stop_reason_detail = (
            "Definido automaticamente após 1 minuto sem seleção de motivo."
        )
        row.reason_pending = False

    db.commit()
    for row in rows:
        db.refresh(row)

    return rows

def _machine_period_to_dict(row: MachineStatePeriod, now: Optional[datetime] = None) -> dict:
    now = now or _utcnow()
    duration = row.duration_seconds
    if row.finished_at is None:
        duration = max(0.0, (now - row.started_at).total_seconds())
    return {
        "id": row.id,
        "instance_id": row.instance_id,
        "line_number": row.line_number,
        "line_name": row.line_name,
        "side": row.side,
        "state": row.state,
        "green_running": row.green_running,
        "yellow_stopped": row.yellow_stopped,
        "red_maintenance": row.red_maintenance,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_seconds": float(duration or 0.0),
        "stop_reason": row.stop_reason,
        "stop_reason_detail": row.stop_reason_detail,
        "reason_pending": bool(row.reason_pending),
        "turno": row.turno,
        "production_date": row.production_date,
    }


@router.get("/machine-time/stop-reasons")
def machine_stop_reasons():
    return {"reasons": MACHINE_STOP_REASONS}


@router.post("/machine-time/state")
def machine_state_event(payload: MachineStateEventIn, db: Session = Depends(get_db)):
    apply_automatic_unjustified_stop_reasons(db)
    state = str(payload.state).strip().upper()
    if state not in VALID_MACHINE_STATES:
        raise HTTPException(status_code=400, detail="Estado de máquina inválido")
    side = str(payload.side).strip().upper()
    if side not in {"A", "B"}:
        raise HTTPException(status_code=400, detail="side deve ser A ou B")

    occurred_at = _normalize_machine_datetime(payload.occurred_at)

    # Não existe fila offline para controle de tempo. A API só aceita o evento
    # quando o heartbeat comprova que o TuboVision está aberto agora. Assim,
    # estados ocorridos com Docker/API desligados não são reconstruídos depois.
    runtime = (
        db.query(LineRuntimeStatus)
        .filter(LineRuntimeStatus.instance_id == payload.instance_id)
        .first()
    )
    if not _runtime_is_live(runtime, occurred_at):
        _close_open_machine_periods_for_instance(
            db,
            payload.instance_id,
            runtime.updated_at if runtime and runtime.updated_at else occurred_at,
        )
        db.commit()
        raise HTTPException(
            status_code=409,
            detail=(
                "Controle de tempo ignorado: TuboVision sem heartbeat online. "
                "Inspeções continuam usando a fila offline normalmente."
            ),
        )

    production_date = occurred_at.date().isoformat()
    active = (
        db.query(MachineStatePeriod)
        .filter(
            MachineStatePeriod.instance_id == payload.instance_id,
            MachineStatePeriod.side == side,
            MachineStatePeriod.finished_at.is_(None),
        )
        .order_by(MachineStatePeriod.started_at.desc())
        .first()
    )
    if active is not None and active.state == state:
        same_signals = (
            int(active.green_running) == int(payload.green_running)
            and int(active.yellow_stopped) == int(payload.yellow_stopped)
            and int(active.red_maintenance) == int(payload.red_maintenance)
        )

        # Mesmo estado + mesmos sinais: apenas responde. Nenhum UPDATE/COMMIT é
        # executado, portanto o banco só muda quando houver alteração real.
        if same_signals:
            return _machine_period_to_dict(active, occurred_at)

        # Houve mudança elétrica, mas a classificação permaneceu a mesma.
        # Atualiza o período atual sem criar uma nova linha de histórico.
        active.green_running = payload.green_running
        active.yellow_stopped = payload.yellow_stopped
        active.red_maintenance = payload.red_maintenance
        db.commit()
        db.refresh(active)
        return _machine_period_to_dict(active, occurred_at)
    if active is not None:
        active.finished_at = occurred_at
        active.duration_seconds = max(0.0, (occurred_at - active.started_at).total_seconds())
    row = MachineStatePeriod(
        instance_id=payload.instance_id,
        line_number=payload.line_number,
        line_name=payload.line_name,
        side=side,
        state=state,
        green_running=payload.green_running,
        yellow_stopped=payload.yellow_stopped,
        red_maintenance=payload.red_maintenance,
        started_at=occurred_at,
        reason_pending=(state == "MAQUINA_PARADA"),
        turno=payload.turno,
        production_date=production_date,
        operator_id=payload.operator_id,
        operator_name=payload.operator_name,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    from .ws_manager import manager as ws_manager
    event = {"type": "machine_state_changed", **_machine_period_to_dict(row, occurred_at)}
    ws_manager.broadcast_global_sync(event)
    ws_manager.broadcast_to_room_sync(payload.instance_id, event)
    return event


@router.get("/machine-time/current")
def machine_time_current(instance_id: Optional[str] = None, side: Optional[str] = None, db: Session = Depends(get_db)):
    apply_automatic_unjustified_stop_reasons(db)
    _close_stale_machine_periods(db)
    query = db.query(MachineStatePeriod).filter(MachineStatePeriod.finished_at.is_(None))
    if instance_id:
        query = query.filter(MachineStatePeriod.instance_id == instance_id)
    if side:
        query = query.filter(MachineStatePeriod.side == str(side).upper())
    rows = query.order_by(MachineStatePeriod.side.asc(), MachineStatePeriod.started_at.desc()).all()
    return [_machine_period_to_dict(row) for row in rows]


@router.get("/machine-time/history")
def machine_time_history(date_str: str = Query(..., alias="date"), turno: Optional[str] = None, instance_id: Optional[str] = None, side: Optional[str] = None, limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db)):
    apply_automatic_unjustified_stop_reasons(db)
    _close_stale_machine_periods(db)
    query = db.query(MachineStatePeriod).filter(MachineStatePeriod.production_date == date_str)
    if turno and str(turno).upper() not in {"AUTO", "TODOS", "ALL", "*"}:
        query = query.filter(MachineStatePeriod.turno == str(turno))
    if instance_id:
        query = query.filter(MachineStatePeriod.instance_id == instance_id)
    if side:
        query = query.filter(MachineStatePeriod.side == str(side).upper())
    rows = query.order_by(MachineStatePeriod.started_at.desc()).limit(limit).all()
    return [_machine_period_to_dict(row) for row in rows]


@router.get("/machine-time/summary")
def machine_time_summary(date_str: str = Query(..., alias="date"), turno: Optional[str] = None, instance_id: Optional[str] = None, side: Optional[str] = None, db: Session = Depends(get_db)):
    apply_automatic_unjustified_stop_reasons(db)
    _close_stale_machine_periods(db)
    query = db.query(MachineStatePeriod).filter(MachineStatePeriod.production_date == date_str)
    if turno and str(turno).upper() not in {"AUTO", "TODOS", "ALL", "*"}:
        query = query.filter(MachineStatePeriod.turno == str(turno))
    if instance_id:
        query = query.filter(MachineStatePeriod.instance_id == instance_id)
    if side:
        query = query.filter(MachineStatePeriod.side == str(side).upper())
    rows = query.all()
    totals = {state: 0.0 for state in VALID_MACHINE_STATES}
    stop_count = 0
    pending_reasons = 0
    now = _utcnow()
    for row in rows:
        duration = row.duration_seconds if row.finished_at else max(0.0, (now - row.started_at).total_seconds())
        totals[row.state] = totals.get(row.state, 0.0) + float(duration or 0.0)
        if row.state == "MAQUINA_PARADA":
            stop_count += 1
            if row.reason_pending:
                pending_reasons += 1
    return {
        "date": date_str,
        "turno": turno,
        "instance_id": instance_id,
        "side": side,
        "totals_seconds": totals,
        "stop_count": stop_count,
        "pending_reasons": pending_reasons,
    }


@router.patch("/machine-time/periods/{period_id}/reason")
def update_machine_stop_reason(period_id: int, payload: MachineStopReasonUpdate, db: Session = Depends(get_db)):
    row = db.query(MachineStatePeriod).filter(MachineStatePeriod.id == period_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Período não encontrado")
    if row.state != "MAQUINA_PARADA":
        raise HTTPException(status_code=400, detail="Motivo só pode ser informado em período de parada")
    reason = str(payload.reason).strip()
    if reason not in MACHINE_STOP_REASONS:
        raise HTTPException(status_code=400, detail="Motivo de parada inválido")
    if reason == "Outro motivo" and not str(payload.detail or "").strip():
        raise HTTPException(status_code=400, detail="Detalhe obrigatório para Outro motivo")
    row.stop_reason = reason
    row.stop_reason_detail = str(payload.detail or "").strip() or None
    row.reason_pending = False
    db.commit()
    db.refresh(row)
    from .ws_manager import manager as ws_manager
    event = {"type": "machine_stop_reason_updated", **_machine_period_to_dict(row)}
    ws_manager.broadcast_global_sync(event)
    ws_manager.broadcast_to_room_sync(row.instance_id, event)
    return event
