import base64
import json
import logging
import os
import urllib.request
from fastapi import APIRouter, HTTPException, status

from schemas.capilar_result import CapilarResultIn, CapilarResultOut
from services.capilar_result_service import capilar_result_service
from ws_broadcast import broadcast_new_result

from datetime import datetime, timezone

_MAIN_API_URL = os.environ.get("MAIN_API_URL", "http://localhost:8000")
logger = logging.getLogger(__name__)


def _notify_main_api_capilar_result(resultado: str, turno: str = "1") -> None:
    """Chama PATCH /api/inspections/capilar-result na API principal para vincular
    o resultado capilar à inspeção visual mais recente sem capilar_result.

    Lê backend-middleware/current_instance.txt para incluir o instance_id correto
    e evitar cruzamento entre câmeras em cenários multi-instância."""
    try:
        instance_id: str | None = None
        try:
            _inst_file = os.path.join(os.path.dirname(__file__), "..", "current_instance.txt")
            with open(_inst_file, encoding="utf-8") as _f:
                _val = _f.read().strip()
                if _val:
                    instance_id = _val
        except FileNotFoundError:
            pass
        except Exception as _exc:
            logger.warning("Falha ao ler current_instance.txt: %s", _exc)

        payload: dict = {"resultado": resultado, "turno": turno}
        if instance_id:
            payload["instance_id"] = instance_id
            logger.info("capilar_result vinculado ao instance_id=%s", instance_id)

        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            f"{_MAIN_API_URL}/api/inspections/capilar-result",
            data=body,
            headers={"Content-Type": "application/json"},
            method="PATCH",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            logger.info("capilar_result notificado à API principal: %s → HTTP %s", resultado, resp.status)
    except Exception as exc:
        logger.warning("Falha ao notificar capilar_result à API principal: %s", exc)

router = APIRouter(prefix="/capilar-results", tags=["capilar-results"])

from services.flow_timer_service import start as flow_timer_start, stop as flow_timer_stop, get_state as flow_timer_get_state, is_running as flow_timer_is_running

# função para serializar um resultado para envio via WebSocket
def _result_to_ws_payload(result) -> dict:
    """
    Serializa resultado para JSON para envio via WebSocket (datetime → ISO, image → URL).
    """
    out = CapilarResultOut.model_validate(result)  # valida o modelo de saída
    d = out.model_dump()  # converte o modelo para um dicionário
    d["timestamp_fim"] = out.timestamp_fim.isoformat()  # formata o timestamp para ISO
    d["imageUrl"] = f"/evidencias/{result.evidence_path}" if result.evidence_path else None  # gera a URL da imagem
    d.pop("image_data", None)  # remove dados binários da imagem, se existirem
    print(f"Broadcasting imageUrl: {d['imageUrl']}")  # loga a URL da imagem
    return d

# rota para listar todos os resultados disponíveis
@router.get("", response_model=list[CapilarResultOut])
def list_capilar_results():
    """
    Lista todos os resultados disponíveis no serviço.
    O frontend faz um GET inicial e recebe atualizações via WebSocket (push).
    """
    # retorna todos os resultados validados no formato esperado
    return [CapilarResultOut.model_validate(r) for r in capilar_result_service.get_all()]

# novo endpoint: sumariza imagens nas pastas `evidencias/ok` e `evidencias/ng`
@router.get("/evidence-summary")
def evidence_summary():
    """Retorna contagem de imagens em `evidencias/ok` e `evidencias/ng`.

    Exemplo de retorno:
      {"ok": 12, "ng": 3, "ok_files": [...], "ng_files": [...]} 

    O caminho verificado tenta (pela ordem): `./evidencias`, `/app/evidencias`.
    """
    import os

    candidates = []
    from os import getenv
    env_path = getenv("EVIDENCE_BASE_PATH")
    if env_path:
        candidates.append(env_path)
    candidates.append(os.path.normpath(os.path.join(os.getcwd(), "..", "evidencias")))
    candidates.append(os.path.join(os.getcwd(), "evidencias"))
    candidates.append("/app/evidencias")
    base = next((p for p in candidates if os.path.isdir(p)), None)
    if base is None:
        return {"ok": 0, "ng": 0, "ok_files": [], "ng_files": [], "base_path": None}

    ok_dir = os.path.join(base, "ok")
    ng_dir = os.path.join(base, "ng")

    def list_files(d: str):
        if not os.path.isdir(d):
            return []
        return [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]

    ok_files = sorted(list_files(ok_dir))
    ng_files = sorted(list_files(ng_dir))

    return {"ok": len(ok_files), "ng": len(ng_files), "ok_files": ok_files, "ng_files": ng_files, "base_path": base}

# rota para teste de vazão
@router.get("/vazao")
def get_vazao_test():
    """
    Simula um teste de vazão e retorna um JSON com status e valor.
    Se um timer estiver ativo, ele é parado e os dados são enviados via WebSocket.
    """
    import random
    from datetime import datetime

    status_val = "NG" if random.random() < 0.3 else "OK"
    valor = random.randint(10000, 12000)

    elapsed_seconds = None
    timer_state = flow_timer_get_state()
    if flow_timer_is_running() and timer_state.get("start_ts"):
        try:
            now = datetime.now(timezone.utc)
            elapsed = now - timer_state.get("start_ts")
            elapsed_seconds = elapsed.total_seconds()
        except Exception:
            elapsed_seconds = None
        # para o timer e reseta os valores
        started_state = flow_timer_stop()
        started_result_id = started_state.get("result_id")

        broadcast_new_result({
            "type": "flow_timer:stop",
            "result_id": started_result_id,
            "elapsed_seconds": elapsed_seconds,
            "status": status_val,
            "valor": valor,
        })

    return {"equipamento": "01", "status": status_val, "valor": valor, "elapsed_seconds": elapsed_seconds}

# rota para buscar um resultado específico pelo ID
@router.get("/{result_id}", response_model=CapilarResultOut)
def get_capilar_result(result_id: int):
    """
    Busca um resultado específico pelo ID.
    Retorna 404 se o resultado não for encontrado.
    """
    result = capilar_result_service.get_by_id(result_id)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resultado não encontrado",
        )
    return CapilarResultOut.model_validate(result)

# rota para criar um novo resultado de capilar
@router.post("", response_model=CapilarResultOut, status_code=status.HTTP_201_CREATED)
def create_capilar_result(payload: CapilarResultIn):
    """
    Cria um novo resultado de capilar e inicia o timer de fluxo.
    Envia o resultado via WebSocket (push) para o frontend.
    """
    resultado = payload.resultado.strip().upper()
    if resultado not in ("APROVADO", "REPROVADO"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="resultado deve ser APROVADO ou REPROVADO")

    try:
        result = capilar_result_service.create(payload)
        if os.getenv('TUBOVISION_DB') == 'elgin' and payload.inspection_id is None:
            return CapilarResultOut.model_validate(result)

        # inicia o timer de fluxo para o novo resultado (serviço compartilhado)
        flow_timer_start(result.id)
        # envia uma mensagem via WebSocket para notificar o início do timer
        ts = flow_timer_get_state().get("start_ts")
        broadcast_new_result({
            "type": "flow_timer:start",
            "result_id": result.id,
            "timestamp_start": ts.isoformat() if ts else None,
        })

        # envia o novo resultado via WebSocket
        broadcast_new_result(_result_to_ws_payload(result))

        # notifica a API principal para atualizar capilar_result na inspeção correspondente (FIFO)
        if os.getenv('TUBOVISION_DB') != 'elgin':
            _notify_main_api_capilar_result(resultado, turno=payload.turno)

        return CapilarResultOut.model_validate(result)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))



