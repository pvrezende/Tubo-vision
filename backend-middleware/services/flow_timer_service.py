from datetime import datetime, timezone
from typing import Optional

# Serviço simples em memória para gerenciar o estado do "flow timer".
# Mantido em serviço para permitir acesso compartilhado entre controllers.
_state = {
    "running": False,
    "start_ts": None,
    "result_id": None,
}


def start(result_id: Optional[int] = None) -> dict:
    """Inicia o timer de fluxo; retorna o estado após a alteração."""
    _state["running"] = True
    _state["start_ts"] = datetime.now(timezone.utc)
    _state["result_id"] = result_id
    return get_state()


def stop() -> dict:
    """Para o timer e zera o estado; retorna o estado anterior."""
    prev = get_state()
    _state["running"] = False
    _state["start_ts"] = None
    _state["result_id"] = None
    return prev


def get_state() -> dict:
    return {
        "running": _state["running"],
        "start_ts": _state["start_ts"],
        "result_id": _state["result_id"],
    }


def is_running() -> bool:
    return bool(_state["running"])