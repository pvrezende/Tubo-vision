import asyncio
from contextlib import asynccontextmanager
import logging
import os
import httpx
from pathlib import Path
from typing import Optional
from datetime import datetime
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)

MIDDLEWARE_MAIN_VERSION = "2026-05-19-evidence-gallery-v2"

from fastapi import FastAPI, WebSocket, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse, PlainTextResponse, HTMLResponse

from config import settings
from controllers import capilar_result_router, serial_router
from services.serial_service import serial_service
from ws_broadcast import set_event_loop, register, unregister, broadcast_new_result

# Configuração da API principal
API_BASE_URL = settings.api_base_url
logging.info(f"API proxy target: {API_BASE_URL}")

# Cliente HTTP reutilizável
http_client = httpx.AsyncClient(timeout=30.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    set_event_loop(asyncio.get_running_loop())
    logging.info("🚀 Backend-middleware starting up...")
    logging.info(f"📡 API proxy configured for: {API_BASE_URL}")

    async def _evidence_watcher(poll_interval: float = 2.0):
        """Monitora `evidencias/ok` e `evidencias/ng` e envia broadcast quando totais mudam."""
        import os
        prev_ok = prev_ng = None

        candidates = [
            os.getenv("EVIDENCE_BASE_PATH", ""),
            os.getenv("EVIDENCES_DIR", ""),
            "/app/ai_module/evidences",
            os.path.normpath(os.path.join(os.getcwd(), "..", "ai_module", "evidences")),
            os.path.normpath(os.path.join(os.getcwd(), "..", "evidences")),
            os.path.normpath(os.path.join(os.getcwd(), "..", "evidencias")),
            os.path.join(os.getcwd(), "evidences"),
            os.path.join(os.getcwd(), "evidencias"),
            "/app/evidences",
            "/app/evidencias",
        ]
        candidates = [p for p in candidates if p]
        base = next((p for p in candidates if os.path.isdir(p)), candidates[0])

        ok_dir = os.path.join(base, "ok")
        ng_dir = os.path.join(base, "ng")

        try:
            os.makedirs(ok_dir, exist_ok=True)
            os.makedirs(ng_dir, exist_ok=True)
        except Exception:
            pass

        while True:
            try:
                ok_files = [f for f in os.listdir(ok_dir) if os.path.isfile(os.path.join(ok_dir, f))]
                ng_files = [f for f in os.listdir(ng_dir) if os.path.isfile(os.path.join(ng_dir, f))]
            except Exception:
                ok_files = []
                ng_files = []

            n_ok = len(ok_files)
            n_ng = len(ng_files)

            if n_ok != prev_ok or n_ng != prev_ng:
                prev_ok, prev_ng = n_ok, n_ng
                broadcast_new_result({
                    "type": "evidence_folders:update",
                    "ok": n_ok,
                    "ng": n_ng,
                    "ok_files": sorted(ok_files)[:20],
                    "ng_files": sorted(ng_files)[:20],
                    "base_path": base,
                })

            await asyncio.sleep(poll_interval)

    watcher_task = asyncio.create_task(_evidence_watcher())

    if settings.serial_port and settings.serial_autoconnect:
        logging.info("startup: attempting auto-connect to serial %s @ %s", settings.serial_port, settings.serial_baudrate)
        from dao.serial_dao import ConnectionRequest
        try:
            res = await serial_service.conectar(ConnectionRequest(port=settings.serial_port, baudrate=settings.serial_baudrate))
            logging.info("startup auto_connect result: %s", res)
            if res.get("connected"):
                try:
                    from controllers.serial_controller import start_serial_watcher, _process_serial_line
                    start_serial_watcher()
                    try:
                        line = serial_service.read(timeout=0.1)
                        if line:
                            logging.info("Auto-read line after connect: %s", line)
                            _process_serial_line(line, source="serial-auto")
                    except Exception as e:
                        logging.exception("Error auto-reading serial after connect: %s", e)
                    try:
                        broadcast_new_result({
                            "type": "flow_timer:stop",
                            "status": "OK",
                            "valor": 0,
                            "elapsed_seconds": 0,
                        })
                    except Exception:
                        logging.exception("Error broadcasting initial flow_timer:stop")
                except Exception:
                    logging.exception("Failed to start serial watcher after auto-connect (startup)")
        except Exception:
            logging.exception("Auto serial connect failed during startup")

    try:
        yield
    finally:
        logging.info("🛑 Backend-middleware shutting down...")
        watcher_task.cancel()
        try:
            await watcher_task
        except asyncio.CancelledError:
            pass
        await http_client.aclose()
        logging.info("✅ Cleanup completed")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    debug=settings.debug,
    lifespan=lifespan,
)


# ============================================================
# EVIDÊNCIAS DA INSPEÇÃO
#
# Estrutura nova esperada:
# ai_module/evidences/DATA/MODELO/ok|ng/arquivo.png
# Exemplo:
# ai_module/evidences/2026-05-19/2504/ng/Evidencia_ID_85_154944_0.20s_73372b.png
#
# URL correspondente:
# http://localhost:8001/evidences/2026-05-19/2504/ng/Evidencia_ID_85_154944_0.20s_73372b.png
# ============================================================

_BACKEND_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _BACKEND_DIR.parent


def _build_evidence_roots() -> list[Path]:
    """Retorna todas as possíveis pastas raiz de evidências, em ordem de prioridade."""
    roots: list[Path] = []

    env_evd = os.getenv("EVIDENCE_BASE_PATH", "").strip()
    env_evidences = os.getenv("EVIDENCES_DIR", "").strip()

    if env_evd:
        roots.append(Path(env_evd))
    if env_evidences:
        roots.append(Path(env_evidences))

    # Docker: esta pasta precisa estar montada no docker-compose.yml.
    roots.extend([
        Path("/app/ai_module/evidences"),
        Path("/app/evidences"),
        Path("/app/evidencias"),
    ])

    # Execução local pelo Python/Uvicorn fora do Docker.
    roots.extend([
        _PROJECT_ROOT / "ai_module" / "evidences",
        _PROJECT_ROOT / "evidences",
        _PROJECT_ROOT / "evidencias",
        Path(os.getcwd()) / "ai_module" / "evidences",
        Path(os.getcwd()) / "evidences",
        Path(os.getcwd()) / "evidencias",
        Path(os.getcwd()).parent / "ai_module" / "evidences",
        Path(os.getcwd()).parent / "evidences",
        Path(os.getcwd()).parent / "evidencias",
    ])

    # Remove duplicados preservando a ordem.
    unique: list[Path] = []
    seen: set[str] = set()

    for root in roots:
        try:
            resolved = str(root.resolve())
        except Exception:
            resolved = str(root)

        if resolved not in seen:
            seen.add(resolved)
            unique.append(root)

    return unique


EVIDENCE_ROOTS = _build_evidence_roots()

# Garante que pelo menos a pasta principal exista.
try:
    primary_root = EVIDENCE_ROOTS[0] if EVIDENCE_ROOTS else Path("/app/ai_module/evidences")
    primary_root.mkdir(parents=True, exist_ok=True)
except Exception:
    logging.exception("Falha ao criar pasta principal de evidências")


def _safe_relative_path(raw_path: str) -> Optional[Path]:
    """Normaliza o caminho recebido pela URL e bloqueia tentativa de sair da pasta."""
    from urllib.parse import unquote

    if not raw_path:
        return None

    clean = unquote(str(raw_path)).replace("\\", "/").lstrip("/")
    parts = [part for part in clean.split("/") if part]

    if not parts:
        return None

    # Segurança contra path traversal: /evidences/../../arquivo
    if any(part == ".." for part in parts):
        return None

    return Path(*parts)


def _find_evidence_file(raw_path: str) -> Optional[Path]:
    """Procura a evidência na estrutura nova e também mantém compatibilidade com a antiga."""
    relative_path = _safe_relative_path(raw_path)
    if relative_path is None:
        return None

    for root in EVIDENCE_ROOTS:
        if not root.exists() or not root.is_dir():
            continue

        candidate = root / relative_path

        try:
            if candidate.exists() and candidate.is_file():
                return candidate
        except Exception:
            logging.exception("Erro verificando evidência: %s", candidate)

    return None


def _serve_evidence_file(path: str):
    file_path = _find_evidence_file(path)

    logging.info(
        "evidence request: %s | found=%s | roots=%s",
        path,
        file_path,
        [str(root) for root in EVIDENCE_ROOTS],
    )

    if not file_path:
        return PlainTextResponse("Not found", status_code=404)

    return FileResponse(
        str(file_path),
        media_type="image/png",
        filename=file_path.name,
    )


@app.get("/evidences/{path:path}")
def get_evidences(path: str):
    return _serve_evidence_file(path)


@app.get("/evidencias/{path:path}")
def get_evidencias(path: str):
    return _serve_evidence_file(path)


@app.get("/api/evidences/debug")
def evidences_debug():
    """Ajuda a diagnosticar se o container está enxergando a pasta correta."""
    data = []

    for root in EVIDENCE_ROOTS:
        info = {
            "path": str(root),
            "exists": root.exists(),
            "is_dir": root.is_dir() if root.exists() else False,
            "sample_files": [],
        }

        if root.exists() and root.is_dir():
            try:
                samples = []
                for current_root, _dirs, files in os.walk(root):
                    for filename in files:
                        if filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                            full = Path(current_root) / filename
                            samples.append(str(full.relative_to(root)).replace("\\", "/"))
                            if len(samples) >= 20:
                                break
                    if len(samples) >= 20:
                        break
                info["sample_files"] = samples
            except Exception as exc:
                info["error"] = str(exc)

        data.append(info)

    return {"roots": data}



# ============================================================
# GALERIA WEB DE EVIDÊNCIAS
#
# Permite abrir no navegador a "pasta" da evidência, sem baixar
# manualmente a imagem. Exemplo:
# http://localhost:8001/evidences-view/2026-05-19/2504/ng
# ============================================================

_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _find_evidence_dir(raw_path: str) -> Optional[Path]:
    """Procura uma pasta de evidências dentro das raízes configuradas."""
    relative_path = _safe_relative_path(raw_path)

    # Quando acessar /evidences-view sem caminho, abre a raiz de evidências.
    if relative_path is None:
        for root in EVIDENCE_ROOTS:
            if root.exists() and root.is_dir():
                return root
        return None

    for root in EVIDENCE_ROOTS:
        if not root.exists() or not root.is_dir():
            continue

        candidate = root / relative_path

        try:
            if candidate.exists() and candidate.is_dir():
                return candidate

            # Se por algum motivo vier o caminho completo do arquivo,
            # abre a pasta pai para a galeria.
            if candidate.exists() and candidate.is_file():
                return candidate.parent
        except Exception:
            logging.exception("Erro verificando pasta de evidências: %s", candidate)

    return None


def _relative_url_path(path: Path, root: Path) -> str:
    """Converte caminho do arquivo para caminho relativo de URL."""
    try:
        rel = path.relative_to(root)
    except Exception:
        rel = path
    return str(rel).replace("\\", "/")


def _serve_evidence_gallery(folder_path: str):
    """Renderiza uma galeria HTML com todas as evidências da pasta solicitada."""
    from html import escape
    from urllib.parse import quote

    evidence_dir = _find_evidence_dir(folder_path)

    logging.info(
        "evidence gallery request: %s | found=%s | roots=%s",
        folder_path,
        evidence_dir,
        [str(root) for root in EVIDENCE_ROOTS],
    )

    if not evidence_dir:
        return HTMLResponse(
            content=f"""
            <!doctype html>
            <html lang="pt-BR">
              <head>
                <meta charset="utf-8" />
                <title>Evidências não encontradas</title>
                <style>
                  body {{ font-family: Arial, sans-serif; background: #0f172a; color: #e2e8f0; padding: 32px; }}
                  code {{ color: #38bdf8; }}
                  .box {{ max-width: 900px; margin: auto; background: #111827; border: 1px solid #334155; border-radius: 16px; padding: 24px; }}
                </style>
              </head>
              <body>
                <div class="box">
                  <h1>Pasta de evidências não encontrada</h1>
                  <p>Caminho solicitado:</p>
                  <code>{escape(folder_path)}</code>
                  <p>Verifique se existe dentro de <code>ai_module/evidences</code>.</p>
                </div>
              </body>
            </html>
            """,
            status_code=404,
        )

    image_files = sorted(
        [p for p in evidence_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTENSIONS],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    used_root = None
    for root in EVIDENCE_ROOTS:
        try:
            evidence_dir.relative_to(root)
            used_root = root
            break
        except Exception:
            continue

    if used_root is None:
        used_root = evidence_dir

    cards = []

    for image in image_files:
        rel_url = _relative_url_path(image, used_root)
        encoded_rel_url = "/".join(quote(part) for part in rel_url.split("/"))
        img_url = f"/evidences/{encoded_rel_url}"
        stat = image.stat()
        size_kb = stat.st_size / 1024
        modified = datetime.fromtimestamp(stat.st_mtime).strftime("%d/%m/%Y %H:%M:%S")

        cards.append(f"""
          <article class="card">
            <a href="{img_url}" target="_blank" rel="noreferrer">
              <img src="{img_url}" alt="{escape(image.name)}" loading="lazy" />
            </a>
            <div class="meta">
              <strong>{escape(image.name)}</strong>
              <span>{modified} · {size_kb:.1f} KB</span>
              <a class="open" href="{img_url}" target="_blank" rel="noreferrer">Abrir imagem</a>
            </div>
          </article>
        """)

    gallery_content = "\n".join(cards) if cards else """
      <div class="empty">
        Nenhuma imagem foi encontrada nesta pasta.
      </div>
    """

    title = f"Evidências - {folder_path}"

    html = f"""
    <!doctype html>
    <html lang="pt-BR">
      <head>
        <meta charset="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>{escape(title)}</title>
        <style>
          :root {{
            color-scheme: dark;
            --bg: #020617;
            --card: #111827;
            --border: #334155;
            --text: #e2e8f0;
            --muted: #94a3b8;
            --accent: #0ea5e9;
          }}
          * {{ box-sizing: border-box; }}
          body {{
            margin: 0;
            font-family: Arial, Helvetica, sans-serif;
            background: radial-gradient(circle at top, #0f172a 0, var(--bg) 48%);
            color: var(--text);
            min-height: 100vh;
            padding: 28px;
          }}
          header {{
            max-width: 1300px;
            margin: 0 auto 22px;
            padding: 20px;
            border: 1px solid var(--border);
            border-radius: 18px;
            background: rgba(15, 23, 42, 0.86);
          }}
          h1 {{ margin: 0 0 8px; font-size: 1.4rem; }}
          .path {{ color: var(--accent); word-break: break-all; font-weight: 700; }}
          .count {{ color: var(--muted); margin-top: 8px; }}
          .grid {{
            max-width: 1300px;
            margin: auto;
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
            gap: 18px;
          }}
          .card {{
            overflow: hidden;
            border: 1px solid var(--border);
            border-radius: 18px;
            background: rgba(17, 24, 39, 0.92);
            box-shadow: 0 12px 30px rgba(0,0,0,.25);
          }}
          .card img {{
            width: 100%;
            height: 220px;
            object-fit: contain;
            display: block;
            background: #020617;
            border-bottom: 1px solid var(--border);
          }}
          .meta {{ padding: 14px; display: grid; gap: 8px; }}
          .meta strong {{ font-size: .9rem; word-break: break-all; }}
          .meta span {{ color: var(--muted); font-size: .82rem; }}
          .open {{
            display: inline-flex;
            justify-content: center;
            text-decoration: none;
            color: white;
            background: var(--accent);
            border-radius: 10px;
            padding: 9px 12px;
            font-weight: 800;
          }}
          .empty {{
            max-width: 1300px;
            margin: auto;
            padding: 30px;
            border: 1px dashed var(--border);
            border-radius: 18px;
            color: var(--muted);
            text-align: center;
          }}
        </style>
      </head>
      <body>
        <header>
          <h1>Galeria de evidências</h1>
          <div class="path">{escape(folder_path)}</div>
          <div class="count">{len(image_files)} imagem(ns) encontrada(s)</div>
        </header>
        <main class="grid">
          {gallery_content}
        </main>
      </body>
    </html>
    """

    return HTMLResponse(content=html)


@app.get("/evidences-view/{folder_path:path}")
def get_evidences_gallery(folder_path: str):
    return _serve_evidence_gallery(folder_path)


@app.get("/evidencias-view/{folder_path:path}")
def get_evidencias_gallery(folder_path: str):
    return _serve_evidence_gallery(folder_path)

logging.info("Evidence roots configured: %s", [str(root) for root in EVIDENCE_ROOTS])


print("WebSocket server initialized at /ws/capilar-results")

allowed = [
    # Frontend antigo desativado:
    # "http://localhost:5173",
    # "http://127.0.0.1:5173",

    "http://localhost:3000",  # possível alternativa futura
    "http://localhost:8082",  # dashboard atual
    "http://127.0.0.1:8082",  # dashboard atual
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
logging.info("CORS enabled for origins: %s", allowed)

app.include_router(capilar_result_router, prefix="/api")
app.include_router(serial_router, prefix="/api")

# ============================================================
# SINCRONIZAÇÃO DO MODELO ATIVO COM A DASHBOARD
# ============================================================
# Estas rotas permitem que o sistema de inspeção informe qual modelo está ativo
# e permitem que a dashboard leia esse modelo automaticamente.
#
# Fluxo esperado:
# app.py / run_app.py  -> POST /api/vision/current-state
# dashboard            -> GET  /api/current-model ou /api/frontend/current-model
# ============================================================


class VisionCurrentStateIn(BaseModel):
    instance_id: Optional[str] = None
    linha: Optional[str] = None
    esteira: Optional[str] = None
    modelo_ativo: Optional[str] = None
    active_model: Optional[str] = None
    model: Optional[str] = None
    status: Optional[str] = "online"


_BACKEND_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _BACKEND_DIR.parent
_CURRENT_STATE_FILE = _BACKEND_DIR / "current_vision_state.json"


def _normalize_model_value(value: Optional[str]) -> str:
    if value is None:
        return ""

    text = str(value).strip()
    if not text:
        return ""

    return text


def _is_valid_model_name(value: Optional[str]) -> bool:
    text = _normalize_model_value(value)
    if not text:
        return False

    upper = text.upper()

    blocked = {
        "APROVADO",
        "REPROVADO",
        "PENDENTE",
        "OK",
        "NG",
        "ONLINE",
        "OFFLINE",
        "TRUE",
        "FALSE",
        "NULL",
        "UNDEFINED",
        "SISTEMA OK",
        "SISTEMA_OK",
        "AGUARDANDO",
        "AGUARDANDO TESTE",
    }

    if upper in blocked:
        return False

    import re

    # Bloqueia hash/ID interno, exemplo: 194e0aa5629b476d
    if re.fullmatch(r"[a-f0-9]{12,}", text, flags=re.I):
        return False

    # Bloqueia UUID completo
    if re.fullmatch(
        r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",
        text,
        flags=re.I,
    ):
        return False

    # Aceita modelo numérico: 0458, 2504, 2515
    if re.fullmatch(r"\d{2,8}", text):
        return True

    # Aceita modelo com letras/números/espaço/hífen/underline: capilar 01
    if re.fullmatch(r"[A-Za-zÀ-ÿ0-9 _-]{2,30}", text) and re.search(r"\d", text):
        return True

    return False


def _read_current_state() -> dict:
    if not _CURRENT_STATE_FILE.exists():
        return {
            "instance_id": "linha_1",
            "linha": "Linha 1",
            "esteira": "Esteira 1",
            "modelo_ativo": "",
            "active_model": "",
            "model": "",
            "status": "offline",
            "updated_at": None,
        }

    try:
        import json

        with open(_CURRENT_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, dict):
            return {}

        return data

    except Exception as exc:
        logging.warning("Falha ao ler estado atual da visão: %s", exc)
        return {}


def _write_current_state(data: dict) -> dict:
    import json

    model = (
        data.get("modelo_ativo")
        or data.get("active_model")
        or data.get("model")
        or ""
    )

    model = _normalize_model_value(model)

    payload = {
        "instance_id": data.get("instance_id") or "linha_1",
        "linha": data.get("linha") or "Linha 1",
        "esteira": data.get("esteira") or "Esteira 1",
        "modelo_ativo": model,
        "active_model": model,
        "model": model,
        "status": data.get("status") or "online",
        "updated_at": datetime.now().isoformat(),
    }

    with open(_CURRENT_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    try:
        broadcast_new_result({
            "type": "active_model_changed",
            "modelo_ativo": model,
            "active_model": model,
            "model": model,
            "instance_id": payload["instance_id"],
            "updated_at": payload["updated_at"],
        })
    except Exception:
        logging.exception("Falha ao enviar broadcast active_model_changed")

    return payload


def _list_created_models() -> list[str]:
    """
    Lista os modelos criados na inspeção.

    Procura em:
    - TUBO-VISION-CAPILAR/ai_module/models
    - TUBO-VISION-CAPILAR/models
    """
    candidates = [
        _PROJECT_ROOT / "ai_module" / "models",
        _PROJECT_ROOT / "models",
    ]

    found: set[str] = set()

    for base in candidates:
        if not base.exists() or not base.is_dir():
            continue

        for item in base.iterdir():
            if item.is_dir() and _is_valid_model_name(item.name):
                found.add(item.name)

    state = _read_current_state()
    active_model = state.get("modelo_ativo") or state.get("active_model") or state.get("model")

    if _is_valid_model_name(active_model):
        found.add(str(active_model).strip())

    return sorted(found, key=lambda x: x.lower())


@app.post("/api/vision/current-state")
def update_vision_current_state(payload: VisionCurrentStateIn):
    model = (
        payload.modelo_ativo
        or payload.active_model
        or payload.model
        or ""
    )

    if model and not _is_valid_model_name(model):
        raise HTTPException(status_code=400, detail="Modelo ativo inválido")

    data = _write_current_state({
        "instance_id": payload.instance_id,
        "linha": payload.linha,
        "esteira": payload.esteira,
        "modelo_ativo": model,
        "active_model": model,
        "model": model,
        "status": payload.status or "online",
    })

    return data


@app.get("/api/vision/current-state")
def get_vision_current_state():
    return _read_current_state()


@app.get("/api/current-model")
def get_current_model():
    state = _read_current_state()
    model = state.get("modelo_ativo") or state.get("active_model") or state.get("model") or ""

    return {
        "modelo_ativo": model,
        "active_model": model,
        "model": model,
        "instance_id": state.get("instance_id"),
        "linha": state.get("linha"),
        "esteira": state.get("esteira"),
        "status": state.get("status"),
        "updated_at": state.get("updated_at"),
    }


@app.get("/api/active-model")
def get_active_model():
    return get_current_model()


@app.get("/api/frontend/current-model")
def get_frontend_current_model():
    return get_current_model()


@app.get("/api/models")
def get_models():
    models = _list_created_models()
    state = _read_current_state()
    model = state.get("modelo_ativo") or state.get("active_model") or state.get("model") or ""

    return {
        "models": models,
        "modelos": models,
        "active_model": model,
        "modelo_ativo": model,
    }


@app.get("/api/available-models")
def get_available_models():
    return get_models()




@app.api_route("/api/dashboard/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_dashboard_api(request: Request, path: str):
    """Proxy para rotas /api/dashboard/* -> API Principal"""
    # Monta a URL de destino
    target_url = f"{API_BASE_URL}/api/dashboard/{path}"
    
    # Copia query parameters
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"
    
    logging.info(f"🔄 Proxy Request: {request.method} {request.url} -> {target_url}")
    logging.info(f"🔍 Headers: {dict(request.headers)}")
    logging.info(f"🎯 Target URL: {target_url}")
    
    try:
        # Faz a requisição para a API principal
        response = await http_client.request(
            method=request.method,
            url=target_url,
            params=None,  # já incluído na URL
            headers={k: v for k, v in request.headers.items() 
                    if k.lower() not in ['host', 'content-length']},
            content=await request.body() if request.method in ["POST", "PUT", "PATCH"] else None,
        )
        
        logging.info(f"✅ API Response: {response.status_code}")
        logging.info(f"🔍 Raw Response Content: {response.text[:200]}...")
        
        # Tenta parsear o JSON com tratamento de erro
        try:
            response_data = response.json()
            logging.info(f"✅ JSON parsed successfully: {response_data}")
        except Exception as json_error:
            logging.error(f"❌ Error parsing JSON from API response: {json_error}")
            logging.error(f"❌ Raw response text: {response.text}")
            # Se não conseguir parsear o JSON, retorna o texto da resposta
            response_data = {"error": "Failed to parse response", "raw_content": response.text}
        
        # Retorna a resposta
        return JSONResponse(
            content=response_data,
            status_code=response.status_code,
            headers={
                k: v for k, v in response.headers.items() 
                if k.lower() not in ['content-length', 'transfer-encoding', 'connection']
            }
        )
        
    except httpx.RequestError as e:
        logging.error(f"❌ Proxy RequestError: {e}")
        logging.error(f"❌ Target URL was: {target_url}")
        raise HTTPException(status_code=503, detail=f"API unavailable: {str(e)}")
    except Exception as e:
        logging.error(f"❌ Proxy unexpected error: {e}")
        logging.error(f"❌ Error type: {type(e)}")
        raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}")


# --- proxy for /api/frontend/* (needed by StatsPanel polling) ------------
@app.api_route("/api/frontend/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_frontend_api(request: Request, path: str):
    """Proxy para rotas /api/frontend/* -> API Principal"""
    # build destination URL
    target_url = f"{API_BASE_URL}/api/frontend/{path}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"
    logging.info(f"🔄 Proxy Request: {request.method} {request.url} -> {target_url}")
    try:
        response = await http_client.request(
            method=request.method,
            url=target_url,
            params=None,
            headers={k: v for k, v in request.headers.items()
                     if k.lower() not in ['host', 'content-length']},
            content=await request.body() if request.method in ["POST", "PUT", "PATCH"] else None,
        )
        try:
            response_data = response.json()
        except Exception:
            response_data = {"error": "Failed to parse response", "raw_content": response.text}
        return JSONResponse(
            content=response_data,
            status_code=response.status_code,
            headers={
                k: v for k, v in response.headers.items()
                if k.lower() not in ['content-length', 'transfer-encoding', 'connection']
            }
        )
    except httpx.RequestError as e:
        logging.error(f"❌ Frontend proxy error: {e}")
        raise HTTPException(status_code=503, detail=f"API unavailable: {str(e)}")
    except Exception as e:
        logging.error(f"❌ Frontend proxy unexpected error: {e}")
        raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}")

@app.api_route("/api/inspections", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_inspections_api(request: Request):
    """Proxy para rotas /api/inspections -> API Principal"""
    try:
        target_url = f"{API_BASE_URL}/api/inspections"
        
        if request.url.query:
            target_url = f"{target_url}?{request.url.query}"
        
        logging.info(f"🔄 Proxy: {request.method} {request.url} -> {target_url}")
        
        response = await http_client.request(
            method=request.method,
            url=target_url,
            headers={k: v for k, v in request.headers.items() 
                    if k.lower() not in ['host', 'content-length']},
            content=await request.body() if request.method in ["POST", "PUT", "PATCH"] else None,
        )
        
        # Tenta parsear o JSON com tratamento de erro
        try:
            response_data = response.json()
        except Exception as json_error:
            logging.error(f"❌ Error parsing JSON from API response: {json_error}")
            # Se não conseguir parsear o JSON, retorna o texto da resposta
            response_data = {"error": "Failed to parse response", "raw_content": response.text}
        
        return JSONResponse(
            content=response_data,
            status_code=response.status_code,
            headers={
                k: v for k, v in response.headers.items() 
                if k.lower() not in ['content-length', 'transfer-encoding', 'connection']
            }
        )
        
    except httpx.RequestError as e:
        logging.error(f"❌ Inspections proxy error: {e}")
        raise HTTPException(status_code=503, detail=f"API unavailable: {str(e)}")
    except Exception as e:
        logging.error(f"❌ Inspections proxy unexpected error: {e}")
        raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}")


@app.get("/ws-info")
def ws_info():
    """Confirma que o servidor está no ar e que o WebSocket está disponível."""
    return {"websocket_path": "/ws/capilar-results", "status": "ok"}


@app.get("/capilar-results/evidence-summary")
def capilar_results_evidence_summary_alias():
    from controllers.capilar_result_controller import evidence_summary
    return evidence_summary()


@app.websocket("/ws/capilar-results")
async def ws_capilar_results(websocket: WebSocket):
    """WebSocket: cliente conecta e recebe push quando há novo resultado (aprovado/reprovado)."""
    try:
        await websocket.accept()
    except Exception as e:
        print(f"WebSocket accept failed: {e}")
        return
    register(websocket)
    try:
        await websocket.send_json({"type": "connected"})
        while True:
            await websocket.receive_text()
    except Exception:
        pass
    finally:
        unregister(websocket)



@app.get("/api/middleware/version")
def middleware_version():
    return {
        "version": MIDDLEWARE_MAIN_VERSION,
        "status": "ok",
        "evidence_roots": [str(root) for root in EVIDENCE_ROOTS],
    }


@app.get("/api/routes/debug")
def routes_debug():
    return {
        "version": MIDDLEWARE_MAIN_VERSION,
        "routes": sorted([getattr(route, "path", "") for route in app.routes]),
    }


@app.get("/evidences-view")
def get_evidences_gallery_root():
    return _serve_evidence_gallery("")


@app.get("/evidences-view/")
def get_evidences_gallery_root_slash():
    return _serve_evidence_gallery("")


@app.get("/evidencias-view")
def get_evidencias_gallery_root():
    return _serve_evidence_gallery("")


@app.get("/evidencias-view/")
def get_evidencias_gallery_root_slash():
    return _serve_evidence_gallery("")


@app.get("/")
def root():
    return {"message": "Backend Test API", "docs": "/docs"}


@app.get("/health")
def health():
    return {"status": "ok"}
