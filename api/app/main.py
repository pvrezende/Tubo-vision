from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import asyncio
import os
import logging  # registrar mensagens importantes durante a execução da aplicação

from .routes import router, apply_automatic_unjustified_stop_reasons
from .ws_routes import ws_router
from .config import STATIC_DASHBOARD_PATH, DB_HOST, DB_PORT, DB_NAME  # importa configurações: caminho do dashboard e detalhes do banco de dados
from .init_db import ensure_tables
from .db import SessionLocal, engine

logger = logging.getLogger(__name__)

async def _auto_stop_reason_worker():
    """Aplica pausa injustificada após 1 minuto sem depender da dashboard."""
    while True:
        await asyncio.sleep(5)
        db = SessionLocal()
        try:
            updated = apply_automatic_unjustified_stop_reasons(db)
            if updated:
                from .ws_manager import manager
                for row in updated:
                    event = {
                        "type": "machine_stop_reason_updated",
                        "id": row.id,
                        "instance_id": row.instance_id,
                        "side": row.side,
                        "state": row.state,
                        "stop_reason": row.stop_reason,
                        "stop_reason_detail": row.stop_reason_detail,
                        "reason_pending": False,
                    }
                    manager.broadcast_global_sync(event)
                    manager.broadcast_to_room_sync(row.instance_id, event)
        except Exception:
            logger.exception("Falha ao aplicar motivo automático de parada")
            db.rollback()
        finally:
            db.close()


app = FastAPI(title="Capilar Inspeção API", version="1.0.0")

@app.on_event("startup")
def on_startup():
    """Cria as tabelas no banco se não existirem (ex.: inspections)."""
    logger.info("Conectando ao banco %s: host=%s port=%s database=%s", engine.dialect.name, engine.url.host, engine.url.port, engine.url.database)
    ensure_tables()

@app.on_event("startup")
async def init_ws_loop():
    """Inicializa o loop asyncio no ConnectionManager na subida do servidor.
    Sem isso, broadcasts chamados antes do primeiro cliente WS conectar
    são silenciosamente ignorados (loop=None)."""
    from .ws_manager import manager
    manager._loop = asyncio.get_running_loop()
    app.state.auto_stop_reason_task = asyncio.create_task(_auto_stop_reason_worker())



@app.on_event("shutdown")
async def stop_auto_reason_worker():
    task = getattr(app.state, "auto_stop_reason_task", None)
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
from .engineering import router as engineering_router
app.include_router(engineering_router)
app.include_router(ws_router)  # WebSocket rooms por instance_id (/ws/{instance_id})

# Serve dashboard static
dash_path = STATIC_DASHBOARD_PATH
if os.path.isdir(dash_path):
    app.mount("/dashboard", StaticFiles(directory=dash_path, html=True), name="dashboard")

# Serve evidence images — /app/evidencias is mounted via Docker volume (./evidencias:/app/evidencias)
evid_path = os.environ.get("EVIDENCE_PATH", "/app/evidencias")
os.makedirs(evid_path, exist_ok=True)
app.mount("/evidencias", StaticFiles(directory=evid_path), name="evidencias")
