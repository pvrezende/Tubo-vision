import json
import time
from datetime import datetime, timedelta, UTC
from urllib.parse import urlparse
from pathlib import Path
import importlib.util

import pytest
from websocket import create_connection


pytestmark = [pytest.mark.integration]


def test_application_initialization(http_session, api_base, middleware_base, dashboard_base, check_dashboard):
    api_health = http_session.get(f"{api_base}/api/health", timeout=10)
    assert api_health.status_code == 200
    assert api_health.json().get("status") == "ok"

    middleware_health = http_session.get(f"{middleware_base}/health", timeout=10)
    assert middleware_health.status_code == 200
    assert middleware_health.json().get("status") == "ok"

    if check_dashboard:
        dashboard_home = http_session.get(dashboard_base, timeout=10)
        assert dashboard_home.status_code == 200


def test_frontend_app_smoke(http_session, frontend_base, require_frontend):
    """Valida se a pasta frontend (app React) esta servindo a shell da aplicacao."""
    try:
        response = http_session.get(frontend_base, timeout=10)
    except Exception as exc:
        if require_frontend:
            raise AssertionError(f"Frontend indisponivel em {frontend_base}: {exc}")
        pytest.skip(f"Frontend nao esta em execucao ({frontend_base}); ignorado por TV_REQUIRE_FRONTEND=0")

    if require_frontend:
        assert response.status_code == 200
    elif response.status_code >= 500:
        pytest.skip(f"Frontend respondeu {response.status_code} e TV_REQUIRE_FRONTEND=0")

    content = response.text.lower()
    assert "<div id=\"root\">" in content or "<div id='root'>" in content


def test_create_and_list_by_instance(http_session, api_base, unique_instance_id, make_inspection_payload):
    item_id = f"ITEM-{unique_instance_id}"
    payload = make_inspection_payload(item_id=item_id, instance_id=unique_instance_id)

    create = http_session.post(
        f"{api_base}/api/inspections",
        params={"instance_id": unique_instance_id},
        data=json.dumps(payload),
        timeout=15,
    )
    assert create.status_code in (200, 201), create.text

    listed = http_session.get(
        f"{api_base}/api/inspections",
        params={"instance_id": unique_instance_id},
        timeout=15,
    )
    assert listed.status_code == 200

    rows = listed.json()
    assert any(r.get("item_id") == item_id for r in rows)
    assert all(r.get("instance_id") == unique_instance_id for r in rows if r.get("item_id") == item_id)


def test_api_to_middleware_communication(http_session, api_base, middleware_base, unique_instance_id, make_inspection_payload):
    item_id = f"BRIDGE-{unique_instance_id}"
    payload = make_inspection_payload(item_id=item_id, instance_id=unique_instance_id)

    created = http_session.post(
        f"{api_base}/api/inspections",
        params={"instance_id": unique_instance_id},
        data=json.dumps(payload),
        timeout=15,
    )
    assert created.status_code in (200, 201), created.text

    # Forward API -> middleware pode ter pequeno atraso de rede/escrita.
    deadline = time.time() + 20
    found = False
    while time.time() < deadline:
        mw = http_session.get(f"{middleware_base}/api/capilar-results", timeout=10)
        assert mw.status_code == 200
        data = mw.json()
        if any(row.get("item_id") == item_id for row in data):
            found = True
            break
        time.sleep(0.6)

    assert found, "Inspecao nao apareceu no middleware; verificar BACKEND_MIDDLEWARE_URL da API em Docker."


def test_websocket_push_on_new_result(http_session, api_base, unique_instance_id, make_inspection_payload):
    # WS da API (room por instance_id) evita acoplamento com fluxo interno do middleware.
    # O objetivo aqui e validar push em tempo real da camada API.
    parsed = urlparse(api_base)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    ws_url = f"{ws_scheme}://{parsed.netloc}/ws/{unique_instance_id}"
    ws = create_connection(ws_url, timeout=8)
    try:
        first_msg = json.loads(ws.recv())
        assert first_msg.get("type") == "connected"

        item_id = f"WS-{unique_instance_id}"
        payload = make_inspection_payload(item_id=item_id, instance_id=unique_instance_id)

        created = http_session.post(
            f"{api_base}/api/inspections",
            params={"instance_id": unique_instance_id},
            data=json.dumps(payload),
            timeout=15,
        )
        assert created.status_code in (200, 201), created.text

        deadline = time.time() + 12
        matched = None
        while time.time() < deadline:
            msg = json.loads(ws.recv())
            if msg.get("item_id") == item_id:
                matched = msg
                break

        assert matched is not None, "Nao recebeu evento WS do item criado dentro do timeout."
        assert matched.get("resultado") == "APROVADO"
    finally:
        ws.close()


def test_full_flow_fifo_and_dashboard_summary(
    http_session,
    api_base,
    unique_instance_id,
    make_inspection_payload,
    today_date,
):
    # Cria 2 itens APROVADOS na visao para a mesma instancia/turno.
    # Depois grava flow_result APROVADO duas vezes e valida FIFO + KPIs.
    base_time = datetime.now(UTC) - timedelta(minutes=10)
    item_1 = f"FIFO-A-{unique_instance_id}"
    item_2 = f"FIFO-B-{unique_instance_id}"

    payload_1 = make_inspection_payload(item_id=item_1, instance_id=unique_instance_id)
    payload_2 = make_inspection_payload(item_id=item_2, instance_id=unique_instance_id)
    payload_1["timestamp_fim"] = (base_time).isoformat()
    payload_2["timestamp_fim"] = (base_time + timedelta(seconds=30)).isoformat()

    for payload in (payload_1, payload_2):
        resp = http_session.post(
            f"{api_base}/api/inspections",
            params={"instance_id": unique_instance_id},
            data=json.dumps(payload),
            timeout=15,
        )
        assert resp.status_code in (200, 201), resp.text

    first_flow = http_session.patch(
        f"{api_base}/api/inspections/flow-result",
        data=json.dumps({"resultado": "APROVADO", "instance_id": unique_instance_id}),
        timeout=15,
    )
    assert first_flow.status_code == 200, first_flow.text

    second_flow = http_session.patch(
        f"{api_base}/api/inspections/flow-result",
        data=json.dumps({"resultado": "APROVADO", "instance_id": unique_instance_id}),
        timeout=15,
    )
    assert second_flow.status_code == 200, second_flow.text

    # Como a atualizacao usa FIFO asc, o primeiro patch deve pegar o item mais antigo.
    assert first_flow.json().get("item_id") == item_1
    assert second_flow.json().get("item_id") == item_2

    summary = http_session.get(
        f"{api_base}/api/dashboard/summary",
        params={"date": today_date, "turno": "1", "instance_id": unique_instance_id},
        timeout=15,
    )
    assert summary.status_code == 200

    data = summary.json()
    assert data["aprovado"] >= 2
    assert data["reprovado"] >= 0


def test_frontend_separate_metrics_and_queue(http_session, api_base, unique_instance_id, make_inspection_payload, today_date):
    item_id = f"FRONT-{unique_instance_id}"
    payload = make_inspection_payload(item_id=item_id, instance_id=unique_instance_id, resultado="APROVADO")

    created = http_session.post(
        f"{api_base}/api/inspections",
        params={"instance_id": unique_instance_id},
        data=json.dumps(payload),
        timeout=15,
    )
    assert created.status_code in (200, 201), created.text

    # Sem flow_result, item deve aparecer como pendente no modulo de vazao.
    frontend_summary = http_session.get(
        f"{api_base}/api/frontend/summary",
        params={"date": today_date, "turno": "1", "instance_id": unique_instance_id},
        timeout=15,
    )
    assert frontend_summary.status_code == 200
    fs = frontend_summary.json()

    assert fs["visao_computacional"]["total"] >= 1
    assert fs["teste_vazao"]["pendente"] >= 1

    queue = http_session.get(
        f"{api_base}/api/frontend/queue-status",
        params={"instance_id": unique_instance_id},
        timeout=15,
    )
    assert queue.status_code == 200
    q = queue.json()
    assert q["total_na_fila"] >= 1
    assert any(row.get("item_id") == item_id for row in q.get("fila_fifo", []))


def test_portcom_simulation_without_hardware(http_session, middleware_base):
    # Simula evento da pedaleira/PLC via HTTP (equivalente ao "start" da serial).
    start = http_session.post(
        f"{middleware_base}/api/serial/receive",
        data=json.dumps({"line": "start", "source": "integration-test"}),
        timeout=15,
    )
    assert start.status_code == 200, start.text
    start_payload = start.json()
    assert start_payload.get("recognized_command") == "start"

    # Simula resposta do equipamento de vazao sem COM real.
    result = http_session.post(
        f"{middleware_base}/api/serial/receive",
        data=json.dumps({"line": "APROVADO 123", "source": "integration-test"}),
        timeout=15,
    )
    assert result.status_code == 200, result.text
    result_payload = result.json()
    assert result_payload.get("recognized_command") == "result"
    assert result_payload.get("status") in {"OK", "NG"}


def test_ai_module_camera_simulation_from_video_file(tmp_path):
    """Simula "camera" usando arquivo de video e valida source_detector sem hardware fisico."""
    cv2 = pytest.importorskip("cv2", reason="opencv-python nao instalado no ambiente de teste")
    np = pytest.importorskip("numpy", reason="numpy nao instalado no ambiente de teste")

    # Carrega o modulo diretamente do arquivo para evitar efeitos colaterais do
    # ai_module/__init__.py (que importa UI Tk/Pillow desnecessariamente neste teste).
    source_detector_path = Path(__file__).resolve().parents[2] / "ai_module" / "source_detector.py"
    spec = importlib.util.spec_from_file_location("source_detector_test_mod", source_detector_path)
    assert spec and spec.loader, "Nao foi possivel carregar ai_module/source_detector.py"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    validate_source = module.validate_source
    get_source_info = module.get_source_info

    video_path = tmp_path / "sim_cam.avi"
    fourcc = cv2.VideoWriter_fourcc(*"XVID")
    writer = cv2.VideoWriter(str(video_path), fourcc, 10.0, (320, 240))
    assert writer.isOpened(), "Falha ao criar video de simulacao para teste"

    # Gera alguns frames sinteticos para simular stream.
    for i in range(15):
        level = 255 if (i % 2) else 30
        frame = np.full((240, 320, 3), level, dtype=np.uint8)
        writer.write(frame)
    writer.release()

    is_valid, message = validate_source(str(video_path))
    assert is_valid, f"Arquivo de simulacao deveria ser valido: {message}"

    info = get_source_info(str(video_path))
    assert info.get("type") == "file"
    assert info.get("valid") is True
    assert info.get("details", {}).get("width", 0) > 0
    assert info.get("details", {}).get("height", 0) > 0
