"""
Push via WebSocket: envia o novo resultado (aprovado/reprovado) a todos os clientes conectados.
Chamado quando POST /api/capilar-results cria um resultado.
"""
import asyncio
import logging
from typing import Any, List

from fastapi import WebSocket

logger = logging.getLogger(__name__)

_loop: asyncio.AbstractEventLoop | None = None
_connections: List[WebSocket] = []


def set_event_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def register(websocket: WebSocket) -> None:
    _connections.append(websocket)
    logger.info("WebSocket conectado; total de clientes: %d", len(_connections))


def unregister(websocket: WebSocket) -> None:
    if websocket in _connections:
        _connections.remove(websocket)
    logger.info("WebSocket desconectado; total de clientes: %d", len(_connections))


async def _send_all(payload: dict) -> None:
    for ws in list(_connections):
        try:
            await ws.send_json(payload)
        except Exception:
            if ws in _connections:
                _connections.remove(ws)


def broadcast_new_result(payload: dict) -> None:
    """Chamado quando POST cria um resultado. Todos os clientes WebSocket recebem o JSON (push)."""
    if not _loop or not _connections:
        return
    try:
        asyncio.run_coroutine_threadsafe(_send_all(payload), _loop)
    except Exception:
        pass
