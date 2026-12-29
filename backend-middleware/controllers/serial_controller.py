from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime, timezone, timedelta
import json
import os
import urllib.request

from services.serial_service import serial_service
from dao.serial_dao import ConnectionRequest, ConnectionStatus, SerialDAO
import logging
import threading
import time

from services.pedal_service import pedal_service
from services.flow_timer_service import start as flow_timer_start, stop as flow_timer_stop, get_state as flow_timer_get_state, is_running as flow_timer_is_running
from services.capilar_result_service import capilar_result_service
from ws_broadcast import broadcast_new_result
from models.pedal_event import PedalEvent
from models.mysql_vazao_result import MysqlVazaoResult
from database import SessionLocal

router = APIRouter(prefix="/serial", tags=["serial"])
logger = logging.getLogger(__name__)

# URL da API principal — padrão localhost:8000, pode ser sobrescrito via env
_MAIN_API_URL = os.environ.get("MAIN_API_URL", "http://localhost:8000")


def _notify_main_api_flow_result(resultado: str, turno: str = "1") -> None:
    """Chama PATCH /api/inspections/flow-result na API principal para vincular
    o resultado de vazão à inspeção visual mais recente sem flow_result.

    Lê backend-middleware/current_instance.txt (escrito pelo run_tk_*.py na
    inicialização) para incluir o instance_id correto e evitar cruzamento
    entre câmeras em cenários multi-instância."""
    try:
        # Lê o instance_id ativo registrado pelo run_tk_*.py
        instance_id: str | None = None
        try:
            _inst_file = os.path.join(os.path.dirname(__file__), "..", "current_instance.txt")
            with open(_inst_file, encoding="utf-8") as _f:
                _val = _f.read().strip()
                if _val:
                    instance_id = _val
        except FileNotFoundError:
            pass  # sem instância registrada ainda — usa heurístico global
        except Exception as _exc:
            logger.warning("Falha ao ler current_instance.txt: %s", _exc)

        payload: dict = {"resultado": resultado, "turno": turno}
        if instance_id:
            payload["instance_id"] = instance_id
            logger.info("flow_result vinculado ao instance_id=%s", instance_id)

        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            f"{_MAIN_API_URL}/api/inspections/flow-result",
            data=body,
            headers={"Content-Type": "application/json"},
            method="PATCH",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            logger.info("flow_result notificado à API principal: %s → HTTP %s", resultado, resp.status)
    except Exception as exc:
        logger.warning("Falha ao notificar flow_result à API principal: %s", exc)

STRICT_PORT_STATUS = {
    "COM9": {"APROVADO"},
}

# background serial watcher (lê linhas automaticamente quando porta conectada)
_watcher_lock = threading.Lock()
_serial_watcher_thread: threading.Thread | None = None
_serial_watcher_stop_event = threading.Event()

_SERIAL_DEDUP_WINDOW_S = 2.0
_last_serial_line: str | None = None
_last_serial_line_ts: float = 0.0


def _save_to_mysql(resultado: str, turno: str = "1") -> None:
    """Salva o resultado de vazão no banco de dados MySQL.
    
    Args:
        resultado: APROVADO/REPROVADO/OK/NG
        turno: Turno operacional (padrão "1")
    """
    try:
        # Normaliza resultado para padrão MySQL
        resultado_normalizado = {
            "OK": "APROVADO",
            "NG": "REPROVADO",
            "APROVADO": "APROVADO",
            "REPROVADO": "REPROVADO"
        }.get(resultado.upper(), resultado.upper())
        
        # Cria sessão do banco
        db = SessionLocal()
        try:
            # Cria novo registro
            novo_resultado = MysqlVazaoResult(
                resultado=resultado_normalizado,
                turno=turno
            )
            
            # Salva no banco
            db.add(novo_resultado)
            db.commit()
            
            logger.info("Resultado salvo no MySQL: resultado=%s turno=%s id=%s", 
                       resultado_normalizado, turno, novo_resultado.id)
                       
        except Exception as e:
            db.rollback()
            logger.error("Erro ao salvar no MySQL: %s", e)
            raise
        finally:
            db.close()
            
    except Exception as e:
        logger.exception("Falha ao processar salvamento no MySQL: %s", e)


def _serial_watcher_loop(poll_interval: float = 0.2):
    """Loop que aguarda por linhas na serial e processa APROVADO/REPROVADO uma única
    vez por ocorrência. Ignora linhas vazias e filtra duplicatas recebidas dentro de
    _SERIAL_DEDUP_WINDOW_S segundos para evitar contagens repetidas.
    """
    logger.info("Serial watcher loop iniciado")
    global _last_serial_line, _last_serial_line_ts
    while not _serial_watcher_stop_event.is_set():
        try:
            line = serial_service.read(timeout=0.5)

            if not line:
                time.sleep(poll_interval)
                continue

            normalized = (line or "").strip()
            if not normalized:
                time.sleep(poll_interval)
                continue

            now_ts = time.time()
            # ignora duplicatas idênticas dentro da janela configurada
            if _last_serial_line is not None and normalized == _last_serial_line and (now_ts - _last_serial_line_ts) < _SERIAL_DEDUP_WINDOW_S:
                logger.debug("Serial watcher: duplicata ignorada (%.2fs): %s", _SERIAL_DEDUP_WINDOW_S, normalized)
                continue

            _last_serial_line = normalized
            _last_serial_line_ts = now_ts

            try:
                _process_serial_line(line, source="serial-watcher")
            except Exception:
                logger.exception("Erro ao processar linha serial no watcher")

        except Exception as e:
            logger.debug("Serial watcher read error: %s", e)
            time.sleep(1.0)
    logger.info("Serial watcher loop finalizado")


def start_serial_watcher() -> None:
    global _serial_watcher_thread
    with _watcher_lock:
        if _serial_watcher_thread and _serial_watcher_thread.is_alive():
            logger.debug("Serial watcher já está rodando")
            return
        _serial_watcher_stop_event.clear()
        _serial_watcher_thread = threading.Thread(target=_serial_watcher_loop, daemon=True, name="serial-watcher")
        _serial_watcher_thread.start()
        logger.info("Serial watcher iniciado")


def stop_serial_watcher(timeout: float = 1.0) -> None:
    global _serial_watcher_thread
    with _watcher_lock:
        _serial_watcher_stop_event.set()
        if _serial_watcher_thread and _serial_watcher_thread.is_alive():
            _serial_watcher_thread.join(timeout)
        _serial_watcher_thread = None
        _serial_watcher_stop_event.clear()
        logger.info("Serial watcher parado")


class SendRequest(BaseModel):
    command: str


class PedalStartRequest(BaseModel):
    equipamento: Optional[str] = "01"
    timestamp: Optional[datetime] = None
    source: Optional[str] = None
    raw: Optional[str] = None
    force_start: Optional[bool] = False


@router.get("/ports", response_model=List[dict])
async def list_ports():
    """Lista todas as portas seriais disponíveis"""
    logger.info("Endpoint GET /api/serial/ports chamado")
    ports = serial_service.listar_portas()
    logger.info("Retornando %d portas seriais", len(ports))
    return ports


@router.post("/connect", response_model=ConnectionStatus)
async def connect(request: ConnectionRequest):
    """Conecta à porta serial"""
    logger.info("Endpoint POST /api/serial/connect chamado: %s", request)
    res = await serial_service.conectar(request)
    logger.info("connect -> %s", res)
    # autostart serial watcher quando conectado com sucesso
    try:
        if res and res.get("connected"):
            start_serial_watcher()
    except Exception:
        logger.exception("Falha ao iniciar serial watcher após conectar")
    return res


@router.post("/disconnect", response_model=ConnectionStatus)
async def disconnect():
    """Desconecta da porta serial"""
    logger.info("Endpoint POST /api/serial/disconnect chamado")
    res = await serial_service.desconectar()
    logger.info("disconnect -> %s", res)
    # parar watcher ao desconectar
    try:
        stop_serial_watcher()
    except Exception:
        logger.exception("Falha ao parar serial watcher na desconexão")
    return res


@router.get("/status", response_model=ConnectionStatus)
async def get_status():
    """Retorna o status atual da conexão"""
    status = serial_service.obter_status()
    logger.info("Endpoint GET /api/serial/status -> %s", status)
    return status


def _process_serial_line(cmd_raw: str, source: str = "serial") -> dict:
    """Processa uma linha textual vinda da serial (ou de um POST simulado) e
    aplica a mesma lógica de `read_serial` (start/result detection + broadcasts).

    Retorna dict compatível com o retorno de `read_serial`.
    """
    import re

    cmd_raw = (cmd_raw or "").strip()
    cmd = cmd_raw.lower()

    # 1) comando 'start'
    if cmd == "start":
        logger.info("Comando 'start' detectado (source=%s) — acionando pedal_start", source)
        req = PedalStartRequest(
            equipamento="01",
            timestamp=datetime.now(timezone.utc),
            source=source,
            raw=cmd_raw,
            force_start=False,
        )
        action_result = pedal_start(req)
        return {"data": cmd_raw, "recognized_command": "start", "action": action_result}

    # 2) resultado de vazão/inspeção via serial (APROVADO/REPROVADO | OK/NG [+ valor])
    # modo estrito por porta: se a porta atual estiver configurada como 'estrita',
    # só aceitará linhas que contenham **exatamente** o token permitido (ex.: 'APROVADO').
    if source == "serial":
        try:
            conn_status = SerialDAO.get_connection_status()
            current_port = conn_status.get("port") if isinstance(conn_status, dict) else None
        except Exception:
            current_port = None
        allowed = STRICT_PORT_STATUS.get(current_port)
        if allowed:
            # aceitar somente se a linha inteira (trim) for exatamente um dos tokens permitidos
            if cmd_raw.strip().upper() not in allowed:
                logger.info("Porta %s em modo estrito: ignorando linha serial não exata: %s", current_port, cmd_raw)
                return {"data": cmd_raw}

    # detectar token (agora permissivo para substrings em modo não-estrito)
    m_status = re.search(r"(aprovad[ao]|reprovad[ao]|ok|ng)", cmd_raw, flags=re.I)
    if m_status:
        token_raw = m_status.group(1)
        token = token_raw.lower()
        raw_status = token_raw.upper()
        status_val = "OK" if (token.startswith("aprov") or token == "ok") else "NG"

        logger.debug("serial status detected: raw=%s status=%s", raw_status, status_val)

        # procura valor (prefer 'valor' seguido por número, senão qualquer inteiro no texto)
        m_val = re.search(r"valor[:=\s]*([0-9]+)", cmd_raw, flags=re.I)
        if not m_val:
            m_val = re.search(r"([0-9]{1,10})", cmd_raw)
        valor = int(m_val.group(1)) if m_val else 0

        # calcula elapsed e para timer se ativo
        elapsed_seconds = None
        started_result_id = None
        timer_state = flow_timer_get_state()
        if flow_timer_is_running() and timer_state.get("start_ts"):
            try:
                now = datetime.now(timezone.utc)
                elapsed = now - timer_state.get("start_ts")
                elapsed_seconds = elapsed.total_seconds()
            except Exception:
                elapsed_seconds = None
            started_state = flow_timer_stop()
            started_result_id = started_state.get("result_id")

        logger.info(
            "Processed serial line (source=%s): raw_status=%s status=%s valor=%s elapsed=%s result_id=%s",
            source,
            raw_status,
            status_val,
            valor,
            elapsed_seconds,
            started_result_id,
        )

        # Salva resultado no banco MySQL
        try:
            # Obtém turno atual (padrão "1" se não encontrar)
            turno_atual = "1"  # TODO: implementar obtenção dinâmica do turno
            _save_to_mysql(raw_status, turno_atual)
            # Vincula o resultado de vazão à inspeção visual mais recente (via API principal)
            _notify_main_api_flow_result(raw_status, turno_atual)
        except Exception:
            logger.exception("Falha ao salvar resultado no MySQL")

        # broadcast para frontend (mesmo formato do /vazao)
        try:
            broadcast_new_result({
                "type": "flow_timer:stop",
                "result_id": started_result_id,
                "elapsed_seconds": elapsed_seconds,
                "status": status_val,
                "raw_status": raw_status,
                "valor": valor,
                "equipamento": "01",
            })
        except Exception:
            logger.exception("Falha ao broadcast flow_timer:stop a partir da serial/process")

        return {
            "recognized_command": "result",
            "status": status_val,
            "raw_status": raw_status,
            "valor": valor,
            "elapsed_seconds": elapsed_seconds,
            "result_id": started_result_id,
        }

    # nenhum comando reconhecido — retorna apenas o texto recebido
    return {"data": cmd_raw}


@router.get("/read")
def read_serial(timeout: float = 1.0):
    logger.info("Endpoint GET /api/serial/read?timeout=%s called", timeout)
    try:
        data = serial_service.read(timeout=timeout)
        return _process_serial_line(data, source="serial")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class SerialReceiveRequest(BaseModel):
    line: str
    source: Optional[str] = "http"


@router.post("/receive")
def receive_serial_line(payload: SerialReceiveRequest):
    """Recebe uma linha textual (ex.: vinda por HTTP) e processa como se fosse serial.

    Útil para dispositivos que enviam via HTTP ou para testes sem hardware serial.
    """
    logger.info("Endpoint POST /api/serial/receive called (source=%s): %s", payload.source, payload.line)
    try:
        return _process_serial_line(payload.line, source=payload.source or "http")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro em receive_serial_line")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/serial/send")
def send(req: SendRequest):
    logger.info("Endpoint POST /api/serial/serial/send -> %s", req.command)
    resposta = SerialDAO.send_command(req.command)
    logger.info("serial.send -> response: %s", resposta)
    return {"sent": req.command, "response": resposta}


@router.post("/pedal/start")
def pedal_start(req: PedalStartRequest):
    """Recebe evento de START proveniente da pedaleira (serial/PLC/adapter).

    Ações:
      - persiste o evento em `pedal_events`
      - tenta associar o timer a um resultado recentemente criado (se houver)
      - inicia o `flow_timer` (se não houver um já em execução) e emite broadcasts
    """
    # persiste evento
    event = PedalEvent(
        equipamento=req.equipamento,
        event_type="start",
        timestamp=req.timestamp or datetime.now(timezone.utc),
        source=req.source,
        raw=req.raw,
    )
    saved = pedal_service.create(event)

    # envia broadcast do evento de pedaleira
    broadcast_new_result({
        "type": "pedal:start",
        "event": saved.model_dump(),
    })

    # se já estiver rodando, respeitar a flag force_start
    if flow_timer_is_running() and not req.force_start:
        return {"started": False, "reason": "timer_already_running", "event_id": saved.id}

    # tenta associar a um resultado recém-criado (janela de 30s)
    assoc_result_id = None
    try:
        recent = capilar_result_service.get_all(limit=1) if os.getenv('TUBOVISION_DB') == 'elgin' else capilar_result_service.get_all()
        if recent:
            latest = recent[0]
            # se o resultado foi criado nos últimos 30s, associe
            # note: capilar_result.created_at é naive (UTC); comparar com datetime.utcnow()
            if latest.created_at and (datetime.utcnow() - latest.created_at) <= timedelta(seconds=30):
                assoc_result_id = latest.id
    except Exception:
        assoc_result_id = None

    # inicia timer (pode receber result_id=None)
    flow_timer_start(assoc_result_id)
    ts = flow_timer_get_state().get("start_ts")

    # broadcast do início do timer (compatível com front-end)
    broadcast_new_result({
        "type": "flow_timer:start",
        "result_id": assoc_result_id,
        "timestamp_start": ts.isoformat() if ts else None,
    })

    return {"started": True, "result_id": assoc_result_id, "event_id": saved.id}
