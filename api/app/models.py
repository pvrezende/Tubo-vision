from sqlalchemy import Column, Integer, String, DateTime, Float, Text, Boolean
from sqlalchemy.sql import func
from sqlalchemy.dialects.mysql import LONGTEXT

from .db import Base


class OeeRegistry(Base):
    __tablename__ = 'oee_registry'
    id = Column(Integer, primary_key=True)
    revision = Column(Integer, nullable=False, default=0)
    payload = Column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)


class OeeRevision(Base):
    __tablename__ = 'oee_revisions'
    id = Column(Integer, primary_key=True, autoincrement=True)
    revision = Column(Integer, nullable=False)
    responsible = Column(String(128), nullable=False)
    note = Column(Text, nullable=False)
    payload = Column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())


class Inspection(Base):
    """
    Registro oficial de cada peça inspecionada pelo TuboVision.

    A tabela mantém os campos antigos para compatibilidade e adiciona os
    metadados necessários para rastreabilidade, qualidade e indicadores
    operacionais do dashboard.
    """

    __tablename__ = "inspections"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identificação e rastreabilidade da peça
    item_id = Column(String(64), nullable=False, index=True)
    track_id = Column(String(64), nullable=True, index=True)

    # Data, hora e turno
    timestamp_fim = Column(DateTime, nullable=False, index=True)
    turno = Column(String(16), nullable=False, index=True)

    # Resultado visual
    # Mantido para compatibilidade com os fluxos existentes.
    resultado = Column(String(16), nullable=False, index=True)
    capilar_result = Column(String(16), nullable=True, index=True)

    # Resultado do teste de vazão
    flow_result = Column(String(16), nullable=True, index=True)

    # Métricas e diagnóstico da inspeção
    confidence = Column(Float, nullable=True)
    inspection_duration_ms = Column(Float, nullable=True)
    motivos_json = Column(Text, nullable=True)
    failure_category = Column(String(64), nullable=True, index=True)
    failure_reason = Column(Text, nullable=True)

    # Identificação do modelo
    model_name = Column(String(64), nullable=True, index=True)
    model_version = Column(String(64), nullable=True)

    # Identificação da linha e lado produtivo
    instance_id = Column(
        String(64),
        nullable=False,
        default="default",
        server_default="default",
        index=True,
    )
    line_number = Column(Integer, nullable=True, index=True)
    line_name = Column(String(128), nullable=True)
    side = Column(String(16), nullable=True, index=True)

    # Câmera utilizada na inspeção
    camera_id = Column(String(64), nullable=True, index=True)
    camera_index = Column(Integer, nullable=True)

    # Operador responsável
    operator_id = Column(String(64), nullable=True, index=True)
    operator_name = Column(String(128), nullable=True)

    # Máquina/computador da linha
    machine_ip = Column(String(64), nullable=True)

    # Evidências e origem
    evidence_path = Column(Text, nullable=True)
    source_mode = Column(
        String(16),
        nullable=False,
        default="OFFLINE",
        server_default="OFFLINE",
    )
    image_data = Column(Text, nullable=True)

    created_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        index=True,
    )


class LineRuntimeStatus(Base):
    """
    Estado operacional mais recente de cada instância do TuboVision.

    Deve existir apenas um registro por instance_id. O heartbeat atualizará
    continuamente esse registro com o estado da linha, câmera e operação.
    """

    __tablename__ = "line_runtime_status"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Identificação da linha
    instance_id = Column(String(64), nullable=False, unique=True, index=True)
    line_number = Column(Integer, nullable=True, index=True)
    line_name = Column(String(128), nullable=True)
    side = Column(String(16), nullable=True, index=True)

    # Estado da operação
    status = Column(
        String(16),
        nullable=False,
        default="OFFLINE",
        server_default="OFFLINE",
        index=True,
    )
    active_model = Column(String(64), nullable=True, index=True)
    available_models_json = Column(Text, nullable=True)

    # Estado e desempenho da câmera
    camera_status = Column(
        String(24),
        nullable=False,
        default="OFFLINE",
        server_default="OFFLINE",
        index=True,
    )
    camera_id = Column(String(64), nullable=True)
    camera_index = Column(Integer, nullable=True)
    camera_fps = Column(Float, nullable=True)
    last_frame_at = Column(DateTime, nullable=True, index=True)
    reconnect_count = Column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    camera_backend = Column(String(64), nullable=True)
    camera_frame_age_sec = Column(Float, nullable=True)
    camera_capture_fps = Column(Float, nullable=True)
    camera_preview_fps = Column(Float, nullable=True)
    camera_buffer_len = Column(Integer, nullable=True)
    camera_dropped_frames = Column(Integer, nullable=True)
    camera_read_failure_count = Column(Integer, nullable=True)
    camera_consecutive_failures = Column(Integer, nullable=True)
    camera_last_read_elapsed_ms = Column(Float, nullable=True)
    camera_average_read_elapsed_ms = Column(Float, nullable=True)
    camera_recovery_attempts = Column(Integer, nullable=True)
    camera_recovery_failure_count = Column(Integer, nullable=True)
    camera_last_recovery_ts = Column(Float, nullable=True)
    camera_last_open_error = Column(Text, nullable=True)
    camera_status_reason = Column(Text, nullable=True)

    # Última atividade produtiva
    last_inspection_at = Column(DateTime, nullable=True, index=True)

    # Operador e máquina
    operator_id = Column(String(64), nullable=True, index=True)
    operator_name = Column(String(128), nullable=True)
    machine_ip = Column(String(64), nullable=True)

    # Controle temporal
    started_at = Column(DateTime, nullable=True)
    updated_at = Column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        index=True,
    )


class MachineStatePeriod(Base):
    """Período persistido de produção, parada, manutenção ou máquina desligada."""

    __tablename__ = "machine_state_periods"

    id = Column(Integer, primary_key=True, autoincrement=True)
    instance_id = Column(String(64), nullable=False, index=True)
    line_number = Column(Integer, nullable=True, index=True)
    line_name = Column(String(128), nullable=True)
    side = Column(String(16), nullable=False, index=True)
    state = Column(String(48), nullable=False, index=True)
    green_running = Column(Integer, nullable=False)
    yellow_stopped = Column(Integer, nullable=False)
    red_maintenance = Column(Integer, nullable=False)
    started_at = Column(DateTime, nullable=False, index=True)
    finished_at = Column(DateTime, nullable=True, index=True)
    duration_seconds = Column(Float, nullable=True)
    stop_reason = Column(String(128), nullable=True, index=True)
    stop_reason_detail = Column(Text, nullable=True)
    reason_pending = Column(Boolean, nullable=False, default=False, server_default="0", index=True)
    turno = Column(String(16), nullable=True, index=True)
    production_date = Column(String(10), nullable=False, index=True)
    operator_id = Column(String(64), nullable=True)
    operator_name = Column(String(128), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())
