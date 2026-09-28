"""
WebSocket routes — dashboard consolidado global + compatibilidade com salas por instance_id.
O frontend conecta em ws://host:8000/ws/global para receber
notificações em tempo real de todas as inspeções consolidadas.
"""
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .ws_manager import manager

logger = logging.getLogger(__name__)

ws_router = APIRouter()


@ws_router.websocket("/ws/global")
async def websocket_global(websocket: WebSocket):
    """
    Endpoint WebSocket global para dashboard consolidado.
    Recebe notificações de todas as instâncias em um único dashboard.
    IMPORTANTE: deve ser declarado ANTES de /ws/{instance_id} para evitar
    que Starlette capture "global" como valor do parâmetro instance_id.
    """
    await manager.connect_global(websocket)
    try:
        # Confirmação de conexão
        await websocket.send_text(json.dumps({"type": "connected", "scope": "global_dashboard"}))
        # Mantém a conexão aberta consumindo (e descartando) mensagens do cliente
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_global(websocket)
        logger.debug("WebSocket Global desconectado")
    except Exception as exc:
        manager.disconnect_global(websocket)
        logger.warning("WebSocket Global erro: %s", exc)


@ws_router.websocket("/ws/{instance_id}")
async def websocket_instance(websocket: WebSocket, instance_id: str):
    """
    Endpoint WebSocket por sala.
    Cada cliente informa o instance_id na URL; o servidor enfileira a conexão
    na sala correspondente e envia apenas broadcasts daquela câmera.
    """
    await manager.connect(websocket, instance_id)
    try:
        # Confirmação de conexão
        await websocket.send_text(json.dumps({"type": "connected", "instance_id": instance_id}))
        # Mantém a conexão aberta consumindo (e descartando) mensagens do cliente
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, instance_id)
        logger.debug("WebSocket desconectado: instance_id=%s", instance_id)
    except Exception as exc:
        manager.disconnect(websocket, instance_id)
        logger.warning("WebSocket erro: instance_id=%s erro=%s", instance_id, exc)
