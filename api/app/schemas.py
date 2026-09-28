from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class InspectionIn(BaseModel):
    """
    Payload oficial de entrada de uma inspeção do TuboVision.

    Os campos novos são opcionais para manter compatibilidade com versões
    anteriores do módulo de visão e do backend-middleware.
    """

    model_config = ConfigDict(protected_namespaces=())

    # Identificação da peça
    item_id: str = Field(..., min_length=1, max_length=64)
    track_id: Optional[str] = Field(default=None, max_length=64)

    # Data, hora e turno
    timestamp_fim: datetime
    turno: str = Field(..., min_length=1, max_length=16)

    # Resultado visual
    resultado: str
    capilar_result: Optional[str] = None
    flow_result: Optional[str] = None

    # Métricas e diagnóstico
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    inspection_duration_ms: Optional[float] = Field(default=None, ge=0.0)
    motivos: Optional[List[str]] = None
    failure_category: Optional[str] = Field(default=None, max_length=64)
    failure_reason: Optional[str] = None

    # Modelo utilizado
    model_name: Optional[str] = Field(default=None, max_length=64)
    model_version: Optional[str] = Field(default=None, max_length=64)

    # Linha e lado produtivo
    instance_id: Optional[str] = Field(default="default", max_length=64)
    line_number: Optional[int] = Field(default=None, ge=1)
    line_name: Optional[str] = Field(default=None, max_length=128)
    side: Optional[str] = Field(default=None, max_length=16)

    # Câmera
    camera_id: Optional[str] = Field(default=None, max_length=64)
    camera_index: Optional[int] = Field(default=None, ge=0)

    # Operador
    operator_id: Optional[str] = Field(default=None, max_length=64)
    operator_name: Optional[str] = Field(default=None, max_length=128)

    # Máquina
    machine_ip: Optional[str] = Field(default=None, max_length=64)

    # Evidência e origem
    evidence_path: Optional[str] = None
    source_mode: str = Field(default="OFFLINE", max_length=16)
    image_data: Optional[str] = None


class InspectionOut(BaseModel):
    """Resposta completa de uma inspeção persistida."""

    model_config = ConfigDict(
        protected_namespaces=(),
        from_attributes=True,
    )

    id: int

    item_id: str
    track_id: Optional[str] = None

    timestamp_fim: datetime
    turno: str

    resultado: str
    capilar_result: Optional[str] = None
    flow_result: Optional[str] = None

    confidence: Optional[float] = None
    inspection_duration_ms: Optional[float] = None
    motivos_json: Optional[str] = None
    failure_category: Optional[str] = None
    failure_reason: Optional[str] = None

    model_name: Optional[str] = None
    model_version: Optional[str] = None

    instance_id: str
    line_number: Optional[int] = None
    line_name: Optional[str] = None
    side: Optional[str] = None

    camera_id: Optional[str] = None
    camera_index: Optional[int] = None

    operator_id: Optional[str] = None
    operator_name: Optional[str] = None
    machine_ip: Optional[str] = None

    evidence_path: Optional[str] = None
    source_mode: str
    image_data: Optional[str] = None

    created_at: Optional[datetime] = None


class FlowResultUpdate(BaseModel):
    """Payload para PATCH /api/inspections/flow-result."""

    resultado: str
    turno: Optional[str] = None
    instance_id: Optional[str] = Field(default=None, max_length=64)


class CapilarResultUpdate(BaseModel):
    """Payload para PATCH /api/inspections/capilar-result."""

    resultado: str
    turno: Optional[str] = None
    instance_id: Optional[str] = Field(default=None, max_length=64)


class SummaryOut(BaseModel):
    date: str
    turno: str
    aprovado: int
    reprovado: int
    total: int
    eficiencia: float


class HourlyPoint(BaseModel):
    hora: str
    aprovado: int
    reprovado: int
    total: int
    eficiencia: float


class InstanceHeartbeatIn(BaseModel):
    """
    Estado periódico enviado por cada janela do TuboVision.

    Todos os campos além de instance_id são opcionais para preservar
    compatibilidade com clientes antigos.
    """

    model_config = ConfigDict(protected_namespaces=())

    instance_id: str = Field(..., min_length=1, max_length=64)

    name: Optional[str] = Field(default=None, max_length=128)
    line_number: Optional[int] = Field(default=None, ge=1)
    line_name: Optional[str] = Field(default=None, max_length=128)
    side: Optional[str] = Field(default=None, max_length=16)

    status: str = Field(default="ONLINE", max_length=16)

    active_model: Optional[str] = Field(default=None, max_length=64)
    modelo_ativo: Optional[str] = Field(default=None, max_length=64)
    selected_model: Optional[str] = Field(default=None, max_length=64)

    available_models: List[str] = Field(default_factory=list)
    modelos_disponiveis: List[str] = Field(default_factory=list)

    camera_status: Optional[str] = Field(default=None, max_length=24)
    camera_id: Optional[str] = Field(default=None, max_length=64)
    camera_index: Optional[int] = Field(default=None, ge=0)
    camera_fps: Optional[float] = Field(default=None, ge=0.0)
    last_frame_at: Optional[datetime] = None
    reconnect_count: int = Field(default=0, ge=0)
    camera_backend: Optional[str] = Field(default=None, max_length=64)
    camera_frame_age_sec: Optional[float] = Field(default=None, ge=0.0)
    camera_capture_fps: Optional[float] = Field(default=None, ge=0.0)
    camera_preview_fps: Optional[float] = Field(default=None, ge=0.0)
    camera_buffer_len: Optional[int] = Field(default=None, ge=0)
    camera_dropped_frames: Optional[int] = Field(default=None, ge=0)
    camera_read_failure_count: Optional[int] = Field(default=None, ge=0)
    camera_consecutive_failures: Optional[int] = Field(default=None, ge=0)
    camera_last_read_elapsed_ms: Optional[float] = Field(default=None, ge=0.0)
    camera_average_read_elapsed_ms: Optional[float] = Field(default=None, ge=0.0)
    camera_recovery_attempts: Optional[int] = Field(default=None, ge=0)
    camera_recovery_failure_count: Optional[int] = Field(default=None, ge=0)
    camera_last_recovery_ts: Optional[float] = None
    camera_last_open_error: Optional[str] = None
    camera_status_reason: Optional[str] = None

    last_inspection_at: Optional[datetime] = None

    operator_id: Optional[str] = Field(default=None, max_length=64)
    operator_name: Optional[str] = Field(default=None, max_length=128)
    machine_ip: Optional[str] = Field(default=None, max_length=64)

    started_at: Optional[datetime] = None


class InstanceHeartbeatOut(BaseModel):
    """Resposta do heartbeat com o estado normalizado da linha."""

    model_config = ConfigDict(from_attributes=True)

    instance_id: str
    name: str
    line_number: int
    line_name: Optional[str] = None
    side: Optional[str] = None

    status: str
    online: bool

    active_model: Optional[str] = None
    available_models: List[str] = Field(default_factory=list)

    camera_status: Optional[str] = None
    camera_id: Optional[str] = None
    camera_index: Optional[int] = None
    camera_fps: Optional[float] = None
    last_frame_at: Optional[datetime] = None
    reconnect_count: int = 0
    camera_backend: Optional[str] = None
    camera_frame_age_sec: Optional[float] = None
    camera_capture_fps: Optional[float] = None
    camera_preview_fps: Optional[float] = None
    camera_buffer_len: Optional[int] = None
    camera_dropped_frames: Optional[int] = None
    camera_read_failure_count: Optional[int] = None
    camera_consecutive_failures: Optional[int] = None
    camera_last_read_elapsed_ms: Optional[float] = None
    camera_average_read_elapsed_ms: Optional[float] = None
    camera_recovery_attempts: Optional[int] = None
    camera_recovery_failure_count: Optional[int] = None
    camera_last_recovery_ts: Optional[float] = None
    camera_last_open_error: Optional[str] = None
    camera_status_reason: Optional[str] = None

    last_inspection_at: Optional[datetime] = None

    operator_id: Optional[str] = None
    operator_name: Optional[str] = None
    machine_ip: Optional[str] = None

    started_at: Optional[datetime] = None
    last_seen: datetime
    updated_at: Optional[datetime] = None


class LineRuntimeStatusOut(BaseModel):
    """Estado operacional persistido de uma linha do TuboVision."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    instance_id: str

    line_number: Optional[int] = None
    line_name: Optional[str] = None
    side: Optional[str] = None

    status: str
    online: bool = False

    active_model: Optional[str] = None
    available_models: List[str] = Field(default_factory=list)

    camera_status: str
    camera_id: Optional[str] = None
    camera_index: Optional[int] = None
    camera_fps: Optional[float] = None
    last_frame_at: Optional[datetime] = None
    reconnect_count: int = 0
    camera_backend: Optional[str] = None
    camera_frame_age_sec: Optional[float] = None
    camera_capture_fps: Optional[float] = None
    camera_preview_fps: Optional[float] = None
    camera_buffer_len: Optional[int] = None
    camera_dropped_frames: Optional[int] = None
    camera_read_failure_count: Optional[int] = None
    camera_consecutive_failures: Optional[int] = None
    camera_last_read_elapsed_ms: Optional[float] = None
    camera_average_read_elapsed_ms: Optional[float] = None
    camera_recovery_attempts: Optional[int] = None
    camera_recovery_failure_count: Optional[int] = None
    camera_last_recovery_ts: Optional[float] = None
    camera_last_open_error: Optional[str] = None
    camera_status_reason: Optional[str] = None

    last_inspection_at: Optional[datetime] = None

    operator_id: Optional[str] = None
    operator_name: Optional[str] = None
    machine_ip: Optional[str] = None

    started_at: Optional[datetime] = None
    updated_at: datetime


class MachineStateEventIn(BaseModel):
    instance_id: str = Field(..., min_length=1, max_length=64)
    line_number: Optional[int] = Field(default=None, ge=1)
    line_name: Optional[str] = Field(default=None, max_length=128)
    side: str = Field(..., min_length=1, max_length=16)
    state: str = Field(..., min_length=1, max_length=48)
    green_running: int = Field(..., ge=0, le=1)
    yellow_stopped: int = Field(..., ge=0, le=1)
    red_maintenance: int = Field(..., ge=0, le=1)
    occurred_at: Optional[datetime] = None
    turno: Optional[str] = Field(default=None, max_length=16)
    operator_id: Optional[str] = Field(default=None, max_length=64)
    operator_name: Optional[str] = Field(default=None, max_length=128)


class MachineStopReasonUpdate(BaseModel):
    reason: str = Field(..., min_length=1, max_length=128)
    detail: Optional[str] = Field(default=None, max_length=1000)


class MachineStatePeriodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    instance_id: str
    line_number: Optional[int] = None
    line_name: Optional[str] = None
    side: str
    state: str
    green_running: int
    yellow_stopped: int
    red_maintenance: int
    started_at: datetime
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    stop_reason: Optional[str] = None
    stop_reason_detail: Optional[str] = None
    reason_pending: bool = False
    turno: Optional[str] = None
    production_date: str
