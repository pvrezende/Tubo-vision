"""
ConnectionManager com suporte a dashboard consolidado global.
Todas as línhas de produção alimentam um dashboard único.
"""
import asyncio
import json
import logging
from typing import Dict, List

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        # room -> lista de WebSockets ativos naquela sala (mantido para compatibilidade)
        self.rooms: Dict[str, List[WebSocket]] = {}
        # Conexões globais para dashboard consolidado
        self.global_connections: List[WebSocket] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, websocket: WebSocket, room: str) -> None:
        # Guarda referência ao loop principal do servidor para broadcasts vindos
        # de handlers síncronos (executados em worker thread).
        self._loop = asyncio.get_running_loop()
        await websocket.accept()
        self.rooms.setdefault(room, []).append(websocket)
        logger.debug("WS conectado: room=%s total=%d", room, len(self.rooms[room]))

    def disconnect(self, websocket: WebSocket, room: str) -> None:
        if room in self.rooms:
            self.rooms[room] = [ws for ws in self.rooms[room] if ws is not websocket]
            logger.debug("WS desconectado: room=%s restantes=%d", room, len(self.rooms[room]))

    async def broadcast_to_room(self, room: str, payload: dict) -> None:
        """Envia mensagem JSON para todos os clientes da sala (async)."""
        connections = self.rooms.get(room, [])
        if not connections:
            return

        text = json.dumps(payload, ensure_ascii=False, default=str)
        dead: List[WebSocket] = []
        for ws in list(connections):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)

        for ws in dead:
            self.disconnect(ws, room)

    async def connect_global(self, websocket: WebSocket) -> None:
        """Conecta ao dashboard global consolidado."""
        self._loop = asyncio.get_running_loop()
        await websocket.accept()
        self.global_connections.append(websocket)
        logger.debug("WS Global conectado: total=%d", len(self.global_connections))

    def disconnect_global(self, websocket: WebSocket) -> None:
        """Desconecta do dashboard global."""
        if websocket in self.global_connections:
            self.global_connections.remove(websocket)
            logger.debug("WS Global desconectado: restantes=%d", len(self.global_connections))

    async def broadcast_global(self, payload: dict) -> None:
        """Envia mensagem JSON para todos os clientes do dashboard global (async)."""
        if not self.global_connections:
            return

        text = json.dumps(payload, ensure_ascii=False, default=str)
        dead: List[WebSocket] = []
        for ws in list(self.global_connections):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)

        for ws in dead:
            self.disconnect_global(ws)

    def broadcast_global_sync(self, payload: dict) -> None:
        """Versão síncrona do broadcast global."""
        try:
            loop = self._loop
            if loop is None:
                logger.warning("broadcast_global_sync ignorado: loop WS ainda não inicializado")
                return
            asyncio.run_coroutine_threadsafe(
                self.broadcast_global(payload), loop
            )
        except Exception as exc:
            logger.warning("broadcast_global_sync falhou: %s", exc)

    def broadcast_to_room_sync(self, room: str, payload: dict) -> None:
        """
        Versão síncrona: chamada a partir de route handlers síncronos do FastAPI.
        FastAPI executa handlers síncronos em um thread-pool, mas o event loop do
        uvicorn continua rodando — usamos run_coroutine_threadsafe para enfileirar
        a coroutine no loop correto sem bloquear a thread atual.
        """
        try:
            loop = self._loop
            if loop is None:
                logger.warning("broadcast_to_room_sync ignorado: loop WS ainda não inicializado")
                return
            asyncio.run_coroutine_threadsafe(
                self.broadcast_to_room(room, payload), loop
            )
        except Exception as exc:
            logger.warning("broadcast_to_room_sync falhou: %s", exc)


# Instância singleton compartilhada por routes.py e ws_routes.py
manager = ConnectionManager()
