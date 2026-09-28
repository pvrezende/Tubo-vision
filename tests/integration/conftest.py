import os
import time
from datetime import datetime, UTC
from urllib.parse import urlparse

import pytest
import requests


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default).rstrip("/")


@pytest.fixture(scope="session")
def api_base() -> str:
    return _env("TV_API_BASE", "http://localhost:8002")


@pytest.fixture(scope="session")
def middleware_base() -> str:
    return _env("TV_MIDDLEWARE_BASE", "http://localhost:8001")


@pytest.fixture(scope="session")
def dashboard_base() -> str:
    return _env("TV_DASHBOARD_BASE", "http://localhost:8082")


# Frontend antigo desativado
# @pytest.fixture(scope="session")
# def frontend_base() -> str:
#     return _env("TV_FRONTEND_BASE", "http://localhost:5173")


@pytest.fixture(scope="session")
def check_dashboard() -> bool:
    return os.environ.get("TV_CHECK_DASHBOARD", "1").lower() in {"1", "true", "yes"}


@pytest.fixture(scope="session")
def ws_url(middleware_base: str) -> str:
    parsed = urlparse(middleware_base)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/ws/capilar-results"


@pytest.fixture(scope="session")
def http_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    return session


def _wait_http_ok(url: str, timeout_s: int = 60) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            response = requests.get(url, timeout=3)
            if response.status_code < 500:
                return True
        except requests.RequestException:
            pass
        time.sleep(1)
    return False


@pytest.fixture(scope="session", autouse=True)
def ensure_services_up(
    api_base: str,
    middleware_base: str,
    dashboard_base: str,
    check_dashboard: bool,
) -> None:
    assert _wait_http_ok(f"{api_base}/api/health", timeout_s=90), (
        f"API indisponivel em {api_base}/api/health. "
        "Se a API roda em Docker, suba com docker compose up -d db api."
    )
    assert _wait_http_ok(f"{middleware_base}/health", timeout_s=90), (
        f"Backend-middleware indisponivel em {middleware_base}/health. "
        "Suba localmente (uvicorn main:app --port 8001) antes dos testes."
    )

    if check_dashboard:
        assert _wait_http_ok(dashboard_base, timeout_s=90), (
            f"Dashboard indisponivel em {dashboard_base}. "
            "Se roda em Docker, suba com docker compose up -d dashboard."
        )


@pytest.fixture
def unique_instance_id() -> str:
    return f"it-{int(time.time() * 1000)}"


@pytest.fixture
def make_inspection_payload():
    def _make(
        item_id: str,
        turno: str = "1",
        resultado: str = "APROVADO",
        instance_id: str | None = None,
    ):
        now = datetime.now(UTC)
        return {
            "item_id": item_id,
            "track_id": f"track-{item_id}",
            "timestamp_fim": now.isoformat(),
            "turno": turno,
            "resultado": resultado,
            "confidence": 0.91,
            "motivos": [],
            "model_version": "integration-test",
            "evidence_path": f"evidencias/{item_id}.jpg",
            "source_mode": "ONLINE",
            "image_data": None,
            "instance_id": instance_id,
        }

    return _make


@pytest.fixture
def today_date() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")
