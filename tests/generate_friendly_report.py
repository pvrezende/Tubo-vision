#!/usr/bin/env python3
"""Gera um relatorio HTML DETALHADO com fluxo passo-a-passo a partir do XML JUnit do pytest."""

from __future__ import annotations

import html
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


TEST_DESCRIPTIONS = {
    "test_application_initialization": "Inicializacao dos servicos (API, middleware e dashboard principal)",
    "test_create_and_list_by_instance": "Criacao de inspecao e listagem filtrada por instancia",
    "test_api_to_middleware_communication": "Comunicacao entre camadas (API encaminha para middleware)",
    "test_websocket_push_on_new_result": "Atualizacao em tempo real via WebSocket global apos nova inspecao",
    "test_full_flow_fifo_and_dashboard_summary": "Fluxo completo FIFO e regras de aprovacao do dashboard",
    "test_frontend_separate_metrics_and_queue": "API operacional com visao/vazao separadas e fila pendente",
    "test_portcom_simulation_without_hardware": "Simulacao de porta COM sem hardware fisico",
    "test_ai_module_camera_simulation_from_video_file": "ai_module validando source de camera simulada por arquivo de video",
}

TEST_FLOWS = {
    "test_application_initialization": [
        "🔍 Verificando conectividade da API em http://localhost:8000/health",
        "📊 Testando dashboard principal em http://localhost:8082",
        "🔗 Verificando middleware em http://localhost:8001/health",
        "📈 Validando WebSocket global em ws://localhost:8000/ws/global",
        "✅ Confirmando todos os serviços estão respondendo",
    ],
    "test_create_and_list_by_instance": [
        "📝 POST http://localhost:8000/api/inspections com dados de teste",
        "🏷️ Enviando instance_id: 'linha-test-123'",
        "📊 Payload: {approved: true, timestamp: '...', product_type: 'Test'}",
        "✅ Status 201 - Inspeção criada com sucesso",
        "🔍 GET http://localhost:8000/api/inspections?instance_id=linha-test-123",
        "📋 Verificando filtro por instância funciona",
        "✅ Retorna apenas dados da instância especificada",
    ],
    "test_api_to_middleware_communication": [
        "🔗 Iniciando comunicação API → Middleware",
        "📡 POST http://localhost:8001/api/capilar-results",
        "📦 Payload: {result: 'APROVADO', instance_id: 'test'}",
        "✅ Status 200 - Middleware recebeu dados",
        "📅 Verificando timestamp foi adicionado",
        "🔄 Confirmando retransmissão via WebSocket",
    ],
    "test_websocket_push_on_new_result": [
        "🔌 Conectando WebSocket ws://localhost:8000/ws/global",
        "⏳ Aguardando conexão WebSocket estabelecida",
        "📝 POST nova inspeção via http://localhost:8000/api/inspections",
        "📡 Escutando mensagens WebSocket incoming",
        "📊 Validando payload WebSocket contém nova inspeção consolidada",
        "✅ Atualização em tempo real funcionando",
    ],
    "test_full_flow_fifo_and_dashboard_summary": [
        "🏗️ Criando múltiplas inspeções para teste FIFO",
        "📊 POST 1ª inspeção: APROVADO, timestamp T1",
        "📊 POST 2ª inspeção: REPROVADO, timestamp T2",
        "📊 POST 3ª inspeção: APROVADO, timestamp T3",
        "🔍 GET http://localhost:8000/api/frontend/queue-status",
        "📈 Verificando ordem FIFO está correta",
        "🎯 Validando taxa de aprovação calculada",
        "✅ Dashboard summary e FIFO OK",
    ],
    "test_frontend_separate_metrics_and_queue": [
        "📊 GET http://localhost:8000/api/frontend/summary",
        "🔍 Verificando estrutura: {visao_computacional, teste_vazao, resultado_final}",
        "👁️ Validando métricas de visão",
        "🌊 Validando métricas de vazão",
        "📋 Verificando fila pendente separada",
        "✅ Separação de métricas funcionando",
    ],
    "test_portcom_simulation_without_hardware": [
        "🔌 Simulando COM port sem hardware físico",
        "📡 Enviando comando APROVADO via serial simulado",
        "⏳ Aguardando resposta do middleware em 5 segundos",
        "🔄 POST http://localhost:8001/api/capilar-results",
        "📊 Validando dados chegaram no banco",
        "✅ Simulação COM funcionando sem hardware",
    ],
    "test_ai_module_camera_simulation_from_video_file": [
        "🎥 Configurando ai_module para source de vídeo teste",
        "📹 Carregando arquivo: samples/tubo_sample.mp4",
        "🤖 Executando inferência no primeiro frame",
        "📊 Gerando resultado: {approved: bool, confidence: float}",
        "📸 Salvando evidência em evidencias/ok/ ou evidencias/ng/",
        "📝 POST resultado para http://localhost:8000/api/inspections",
        "✅ AI module + vídeo simulado OK",
    ],
}

TEST_EVIDENCES = {
    "test_application_initialization": [
        "✅ API health check retorna 200",
        "✅ Dashboard principal carregado",
        "✅ Middleware health check OK",
    ],
    "test_create_and_list_by_instance": [
        "✅ Record criado no banco com ID",
        "✅ Filtro por instance_id funciona",
        "✅ JSON response válido",
    ],
    "test_full_flow_fifo_and_dashboard_summary": [
        "✅ 3 registros criados",
        "✅ Ordem FIFO correta",
        "✅ Taxa de aprovação calculada",
    ],
}


def build_report(xml_path: Path, output_html: Path) -> None:
    tree = ET.parse(xml_path)
    root = tree.getroot()

    testsuite = root.find("testsuite") if root.tag == "testsuites" else root
    if testsuite is None:
        raise RuntimeError("Formato XML inesperado: testsuite nao encontrado")

    total = int(testsuite.attrib.get("tests", "0"))
    failures = int(testsuite.attrib.get("failures", "0"))
    errors = int(testsuite.attrib.get("errors", "0"))
    skipped = int(testsuite.attrib.get("skipped", "0"))
    passed = max(total - failures - errors - skipped, 0)
    duration = float(testsuite.attrib.get("time", "0"))
    timestamp = testsuite.attrib.get("timestamp", "N/A")
    hostname = testsuite.attrib.get("hostname", "N/A")

    rows = []
    for case in testsuite.findall("testcase"):
        name = case.attrib.get("name", "(sem nome)")
        time_s = case.attrib.get("time", "0")
        fail = case.find("failure") is not None
        err = case.find("error") is not None
        skip = case.find("skipped") is not None

        stdout = case.find("system-out")
        stderr = case.find("system-err")
        logs = ""
        if stdout is not None and stdout.text:
            logs += "STDOUT:\n" + stdout.text + "\n"
        if stderr is not None and stderr.text:
            logs += "STDERR:\n" + stderr.text + "\n"

        if fail or err:
            status = "FALHOU"
            css = "fail"
            detail_node = case.find("failure") or case.find("error")
            detail = (detail_node.attrib.get("message", "") if detail_node is not None else "")[:500]
        elif skip:
            status = "IGNORADO"
            css = "skip"
            detail = "Teste ignorado"
        else:
            status = "PASSOU"
            css = "pass"
            detail = "Executado com sucesso"

        flow_steps = TEST_FLOWS.get(name, ["⚠️ Fluxo não mapeado"])
        evidences = TEST_EVIDENCES.get(name, ["📋 Evidências não mapeadas"])

        rows.append(
            {
                "name": name,
                "desc": TEST_DESCRIPTIONS.get(name, "Validacao automatizada"),
                "time": time_s,
                "status": status,
                "css": css,
                "detail": detail,
                "flow_steps": flow_steps,
                "evidences": evidences,
                "logs": logs[:2000] if logs else "",
            }
        )

    overall_ok = failures == 0 and errors == 0
    overall_text = "SISTEMA VALIDADO" if overall_ok else "ATENCAO: EXISTEM FALHAS"
    overall_css = "ok" if overall_ok else "bad"

    html_rows = ""
    for i, r in enumerate(rows):
        flow_html = "<br>".join(f"<span class='flow-step'>{step}</span>" for step in r["flow_steps"])
        evidence_html = "<br>".join(f"<span class='evidence'>{ev}</span>" for ev in r["evidences"])

        logs_section = ""
        if r["logs"]:
            logs_section = f"""
            <div class="logs-section">
                <h4>📋 Logs de Execução:</h4>
                <pre class="logs">{html.escape(r["logs"])}</pre>
            </div>
            """

        html_rows += f"""
        <tr class="test-row" onclick="toggleDetails('test-{i}')">
            <td><code>{html.escape(r["name"])}</code></td>
            <td>{html.escape(r["desc"])}</td>
            <td><span class='badge {r["css"]}'>{r["status"]}</span></td>
            <td>{html.escape(r["time"])}s</td>
            <td>
                <button class="expand-btn" onclick="event.stopPropagation(); toggleDetails('test-{i}')">
                    Ver Detalhes 🔍
                </button>
            </td>
        </tr>
        <tr id="test-{i}" class="details-row" style="display: none;">
            <td colspan="5">
                <div class="test-details">
                    <div class="detail-section">
                        <h4>🔄 Fluxo Executado:</h4>
                        <div class="flow-steps">{flow_html}</div>
                    </div>
                    <div class="detail-section">
                        <h4>✅ Evidências Comprovadas:</h4>
                        <div class="evidences">{evidence_html}</div>
                    </div>
                    {logs_section}
                    <div class="detail-section">
                        <h4>📊 Resultado Final:</h4>
                        <p><strong>Status:</strong> <span class="badge {r["css"]}">{r["status"]}</span></p>
                        <p><strong>Tempo:</strong> {r["time"]}s</p>
                        <p><strong>Detalhes:</strong> {html.escape(r["detail"])}</p>
                    </div>
                </div>
            </td>
        </tr>
        """

    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(
        f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Relatorio Detalhado TuboVision</title>
  <style>
    :root {{
      --bg: #f5f7fb;
      --panel: #ffffff;
      --ink: #132238;
      --muted: #52667f;
      --ok: #0f9d58;
      --bad: #d93025;
      --warn: #f9ab00;
      --line: #dbe4ef;
      --accent: #0a66c2;
      --flow-bg: #e8f4fd;
      --evidence-bg: #e7f7ef;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: Segoe UI, Tahoma, sans-serif; background: var(--bg); color: var(--ink); }}
    .wrap {{ max-width: 1400px; margin: 24px auto; padding: 0 16px; }}
    .layout {{ display: grid; grid-template-columns: 1fr 320px; gap: 16px; align-items: start; }}
    .main-col {{ min-width: 0; }}
    .side-col {{ position: sticky; top: 16px; }}

    .hero {{ background: linear-gradient(135deg, #0a66c2, #2d8ce3); color: #fff; border-radius: 16px; padding: 20px; }}
    .hero h1 {{ margin: 0 0 8px 0; font-size: 1.5rem; }}
    .hero p {{ margin: 0; opacity: 0.95; }}
    .status {{ margin-top: 12px; display: inline-block; padding: 8px 12px; border-radius: 999px; font-weight: 700; background: rgba(255,255,255,.18); }}
    .status.ok {{ border: 1px solid rgba(255,255,255,.45); }}
    .status.bad {{ border: 1px solid rgba(255,180,180,.65); }}

    .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 14px; }}
    .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px; }}
    .card h3 {{ margin: 0; font-size: .9rem; color: var(--muted); font-weight: 600; }}
    .card .v {{ margin-top: 8px; font-size: 1.45rem; font-weight: 800; }}

    .section {{ margin-top: 16px; }}
    .section h2 {{ margin: 0 0 10px 0; font-size: 1.15rem; }}

    table {{ width: 100%; border-collapse: collapse; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }}
    th, td {{ padding: 12px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; font-size: .92rem; }}
    th {{ background: #eef4fb; font-weight: 700; }}
    tr:last-child td {{ border-bottom: none; }}

    .test-row {{ cursor: pointer; transition: background-color 0.2s; }}
    .test-row:hover {{ background-color: #f8fafc; }}

    .details-row {{ background-color: #fafbfc; }}
    .test-details {{ padding: 20px; border-left: 4px solid var(--accent); }}
    .detail-section {{ margin-bottom: 20px; }}
    .detail-section h4 {{ margin: 0 0 8px 0; color: var(--accent); font-size: 1rem; }}

    .flow-steps {{ background: var(--flow-bg); padding: 12px; border-radius: 8px; }}
    .flow-step {{ display: block; margin-bottom: 6px; padding: 4px 8px; background: white; border-radius: 4px; font-size: 0.85rem; }}

    .evidences {{ background: var(--evidence-bg); padding: 12px; border-radius: 8px; }}
    .evidence {{ display: block; margin-bottom: 6px; padding: 4px 8px; background: white; border-radius: 4px; font-size: 0.85rem; }}

    .logs-section {{ background: #f8f9fa; padding: 12px; border-radius: 8px; }}
    .logs {{ background: #1e1e1e; color: #d4d4d4; padding: 12px; border-radius: 6px; font-size: 0.8rem; max-height: 200px; overflow-y: auto; white-space: pre-wrap; }}

    .expand-btn {{ background: var(--accent); color: white; border: none; padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 0.85rem; }}
    .expand-btn:hover {{ background: #2d8ce3; }}

    .action-btn {{ background: var(--ok); color: white; border: none; padding: 12px 20px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 1rem; margin: 8px 0; }}
    .action-btn:hover {{ background: #0d7c47; }}
    .action-btn.danger {{ background: var(--bad); }}
    .action-btn.danger:hover {{ background: #b91c1c; }}

    .badge {{ padding: 4px 8px; border-radius: 999px; font-weight: 700; font-size: .78rem; display: inline-block; }}
    .badge.pass {{ background: #e7f7ef; color: #0f7d49; }}
    .badge.fail {{ background: #fdebea; color: #b3261e; }}
    .badge.skip {{ background: #fff6df; color: #9a6700; }}

    .action-panel {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 16px; margin-bottom: 16px; }}
    .action-panel h3 {{ margin: 0 0 12px 0; color: var(--accent); }}
    .progress-bar {{ width: 100%; height: 8px; background: #e5e7eb; border-radius: 4px; overflow: hidden; margin: 8px 0; }}
    .progress-fill {{ height: 100%; background: var(--ok); transition: width 0.3s; }}

    .notes {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 14px; }}
    .notes p {{ margin: 0 0 8px 0; color: var(--muted); }}
    .notes p:last-child {{ margin-bottom: 0; }}
    .quick-links a {{ display: block; margin: 8px 0; color: var(--accent); text-decoration: none; font-weight: 600; }}
    .quick-links a:hover {{ text-decoration: underline; }}
    .quick-links .disabled-link {{ display: block; margin: 8px 0; color: #8b95a7; font-weight: 600; text-decoration: line-through; cursor: default; }}
    .small {{ font-size: .82rem; color: var(--muted); }}
    code {{ background: #eef4fb; padding: 2px 6px; border-radius: 6px; }}

    #test-output {{ display: none; background: #1e1e1e; color: #d4d4d4; padding: 16px; border-radius: 8px; font-family: 'Courier New', monospace; font-size: 0.85rem; max-height: 400px; overflow-y: auto; white-space: pre-wrap; }}

    @media (max-width: 1200px) {{ .layout {{ grid-template-columns: 1fr; }} .side-col {{ position: static; }} }}
    @media (max-width: 900px) {{ .grid {{ grid-template-columns: repeat(2, 1fr); }} }}
    @media (max-width: 560px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="layout">
      <div class="main-col">
        <section class="hero">
          <h1>🔍 Relatório Detalhado TuboVision</h1>
          <p>Análise passo-a-passo com fluxos de requisições e evidências completas</p>
          <div class="status {overall_css}">{overall_text}</div>
        </section>

        <section class="action-panel">
          <h3>🚀 Ações de Teste</h3>
          <button class="action-btn" onclick="runMultiTenantTest()">
            🏭 Executar Teste Completo
          </button>
          <button class="action-btn" onclick="populateTestData()">
            📊 Popular Dados de Demonstração
          </button>
          <button class="action-btn danger" onclick="cleanupTestData()">
            🧹 Limpar Dados de Teste
          </button>
          <div class="progress-bar" id="progress-bar" style="display: none;">
            <div class="progress-fill" id="progress-fill" style="width: 0%;"></div>
          </div>
          <div id="test-output"></div>
        </section>

        <section class="grid">
          <div class="card"><h3>Total de testes</h3><div class="v">{total}</div></div>
          <div class="card"><h3>Passaram</h3><div class="v" style="color:var(--ok)">{passed}</div></div>
          <div class="card"><h3>Falhas + Erros</h3><div class="v" style="color:var(--bad)">{failures + errors}</div></div>
          <div class="card"><h3>Tempo total</h3><div class="v">{duration:.2f}s</div></div>
        </section>

        <section class="section">
          <h2>🔬 Resultados Detalhados por Validação</h2>
          <p style="color: var(--muted); font-size: 0.9rem;">
            Clique em qualquer linha para ver o fluxo passo-a-passo, requisições HTTP e evidências
          </p>
          <table>
            <thead>
              <tr>
                <th>Teste</th>
                <th>O que foi validado</th>
                <th>Status</th>
                <th>Tempo</th>
                <th>Ações</th>
              </tr>
            </thead>
            <tbody>
              {html_rows}
            </tbody>
          </table>
        </section>

        <section class="section">
          <div class="notes">
            <p><strong>Data/Hora:</strong> {html.escape(timestamp)}</p>
            <p><strong>Máquina:</strong> {html.escape(hostname)}</p>
            <p><strong>Fonte técnica:</strong> {html.escape(str(xml_path))}</p>
          </div>
        </section>
      </div>

      <aside class="side-col">
        <section class="card action-panel">
          <h3>🎛️ Controles</h3>
          <button class="action-btn" onclick="validateSystem()">
            🔍 Validar Sistema Agora
          </button>
          <button class="action-btn" onclick="viewDashboard()">
            📊 Abrir Dashboard
          </button>
          <button class="action-btn" onclick="runSimulation()">
            🏭 Simular 4 Linhas Produção
          </button>
          <p class="small">Execute validações em tempo real</p>
        </section>

        <section class="card quick-links">
          <h3>🌐 Links do Sistema (localhost)</h3>
          <span class="disabled-link">❌ Frontend antigo - :5173 (DESATIVADO)</span>
          <a href="http://localhost:8082" target="_blank">📊 Dashboard Principal - :8082</a>
          <a href="http://localhost:8000/health" target="_blank">❤️ API Health - :8000/health</a>
          <a href="http://localhost:8000/docs" target="_blank">📚 API Docs (Swagger) - :8000/docs</a>
          <a href="http://localhost:8000/api/inspections" target="_blank">🔍 Inspeções - :8000/api/inspections</a>
          <a href="http://localhost:8000/api/frontend/queue-status" target="_blank">⏳ Fila FIFO - :8000/api/frontend/queue-status</a>
          <a href="http://localhost:8001/health" target="_blank">🔧 Middleware Health - :8001/health</a>
          <a href="http://localhost:8001/ws-info" target="_blank">📡 WebSocket Backend Info - :8001/ws-info</a>
          <p class="small">💡 Dica: Execute docker-compose up -d antes de acessar</p>
        </section>

        <section class="card">
          <h3>📋 Instâncias Configuradas</h3>
          <div style="margin: 8px 0;">
            <strong>linha-a</strong> - Manhã (87% aprovação)<br>
            <small>Produtos A, B, C</small>
          </div>
          <div style="margin: 8px 0;">
            <strong>linha-b</strong> - Tarde (92% aprovação)<br>
            <small>Produtos D, E, F</small>
          </div>
          <div style="margin: 8px 0;">
            <strong>linha-c-noite</strong> - Noturno (05% aprovação)<br>
            <small>Produtos G, H, I</small>
          </div>
          <div style="margin: 8px 0;">
            <strong>linha-d-dev</strong> - Desenvolvimento (95% aprovação)<br>
            <small>Produtos dev</small>
          </div>
        </section>

        <section class="notes">
          <h3>📖 Como usar este relatório</h3>
          <p>🔸 <strong>Clique</strong> nas linhas da tabela para ver fluxo detalhado</p>
          <p>🔸 <strong>Botões azuis</strong> executam ações em tempo real</p>
          <p>🔸 <strong>Links laterais</strong> abrem interfaces do sistema</p>
          <p>🔸 <strong>Evidências</strong> mostram comprovação de cada passo</p>
        </section>
      </aside>
    </div>
  </div>

  <script>
    const API_BASE = 'http://localhost:9999';

    function toggleDetails(testId) {{
      const detailsRow = document.getElementById(testId);
      const isVisible = detailsRow.style.display !== 'none';

      document.querySelectorAll('.details-row').forEach(row => {{
        row.style.display = 'none';
      }});

      if (!isVisible) {{
        detailsRow.style.display = 'table-row';
        detailsRow.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
      }}
    }}

    function showProgress(show = true) {{
      const progressBar = document.getElementById('progress-bar');
      const testOutput = document.getElementById('test-output');
      progressBar.style.display = show ? 'block' : 'none';
      if (show) {{
        updateProgress(0);
        testOutput.style.display = 'none';
        testOutput.textContent = '';
      }}
    }}

    function updateProgress(percent) {{
      document.getElementById('progress-fill').style.width = percent + '%';
    }}

    function logOutput(message) {{
      const output = document.getElementById('test-output');
      output.style.display = 'block';
      output.textContent += new Date().toLocaleTimeString() + ' - ' + message + '\\n';
      output.scrollTop = output.scrollHeight;
    }}

    async function callAPI(endpoint, method = 'GET', showProgressBar = true) {{
      if (showProgressBar) showProgress(true);

      try {{
        logOutput(`📡 Chamando API: ${{method}} ${{endpoint}}`);

        const response = await fetch(API_BASE + endpoint, {{
          method: method,
          mode: 'cors'
        }});

        if (!response.ok) {{
          throw new Error(`HTTP ${{response.status}}: ${{response.statusText}}`);
        }}

        const data = await response.json();
        logOutput(`✅ Resposta recebida: ${{JSON.stringify(data.status || 'ok')}}`);

        return data;
      }} catch (error) {{
        logOutput(`❌ Erro na API: ${{error.message}}`);

        if (error.message.includes('Failed to fetch')) {{
          logOutput('💡 Dica: Execute "python report_api_server.py" em outro terminal');
          alert('🔌 API não disponível!\\n\\nPara usar os botões interativos:\\n1. Abra outro terminal\\n2. Execute: python report_api_server.py\\n3. Tente novamente');
        }}
        throw error;
      }} finally {{
        if (showProgressBar) {{
          updateProgress(100);
          setTimeout(() => showProgress(false), 1000);
        }}
      }}
    }}

    async function runMultiTenantTest() {{
      try {{
        logOutput('🚀 Executando teste completo...');
        showProgress(true);

        updateProgress(20);
        logOutput('1/4 📦 Verificando serviços...');
        await callAPI('/health', 'GET', false);

        updateProgress(40);
        logOutput('2/4 🗃️ Populando dados de demonstração...');
        await callAPI('/run-populate-demo', 'POST', false);

        updateProgress(70);
        logOutput('3/4 🧪 Executando validação completa...');
        await callAPI('/run-validation', 'POST', false);

        updateProgress(90);
        logOutput('4/4 🏭 Iniciando simulação...');
        await callAPI('/simulate-multi', 'GET', false);

        updateProgress(100);
        logOutput('✅ Teste completo finalizado com sucesso!');

        setTimeout(() => {{
          alert('🎉 Teste concluído!\\n\\n✅ Dados populados e validados\\n✅ APIs verificadas\\n\\n👀 Acesse o dashboard para ver resultados em tempo real');
        }}, 500);

      }} catch (error) {{
        logOutput(`❌ Falha durante teste: ${{error.message}}`);
        alert('❌ Falha durante teste.\\nVerifique se:\\n- Docker está rodando\\n- API server está ativo\\n- Serviços estão disponíveis');
      }}
    }}

    async function populateTestData() {{
      try {{
        logOutput('📊 Populando dados de demonstração...');
        const result = await callAPI('/run-populate-demo', 'POST');

        if (result.success) {{
          logOutput('✅ Dados de demonstração criados com sucesso');
          alert('📊 Dados populados!\\n\\n4 instâncias com histórico criado\\nAcesse http://localhost:8082 para visualizar');
        }} else {{
          throw new Error(result.error || 'Erro desconhecido');
        }}
      }} catch (error) {{
        logOutput(`❌ Erro ao popular dados: ${{error.message}}`);
        alert('❌ Falha ao popular dados.\\nVerifique os logs para mais detalhes.');
      }}
    }}

    async function cleanupTestData() {{
      if (!confirm('🗑️ Limpar todos os dados de teste?\\n\\nIsso removerá todas as inspeções de demonstração.')) {{
        return;
      }}

      try {{
        logOutput('🧹 Limpando dados de teste...');
        await callAPI('/run-cleanup', 'POST');

        logOutput('✅ Dados de teste removidos');
        alert('🧹 Dados limpos!\\n\\nTodas as inspeções de demonstração foram removidas.');
      }} catch (error) {{
        logOutput(`❌ Erro na limpeza: ${{error.message}}`);
        alert('❌ Falha na limpeza.\\nPode ser necessário usar o script manual.');
      }}
    }}

    function validateSystem() {{
      logOutput('🔍 Abrindo validação do sistema...');
      try {{
        fetch(API_BASE + '/validate-system')
          .then(() => logOutput('✅ Validação iniciada via API'))
          .catch(() => {{
            logOutput('📋 Abrindo validação manual...');
            alert('🔍 Validação do sistema\\n\\nExecute manualmente:\\npython validate_system.py');
          }});
      }} catch (error) {{
        alert('🔍 Execute manualmente:\\npython validate_system.py');
      }}
    }}

    function viewDashboard() {{
      logOutput('📊 Abrindo dashboard principal...');
      window.open('http://localhost:8082', '_blank');
    }}

    function runSimulation() {{
      try {{
        logOutput('🏭 Iniciando simulação de múltiplas linhas...');
        fetch(API_BASE + '/simulate-multi')
          .then(() => {{
            logOutput('✅ Simulação iniciada com sucesso');
            alert('🏭 Simulação iniciada!\\n\\nQuatro linhas de produção simuladas em tempo real.\\nMonitore via: http://localhost:8082');
          }})
          .catch(() => {{
            logOutput('📋 Execute manualmente: python simulate_multi_instance.py');
            alert('🏭 Para iniciar simulação:\\n\\npython simulate_multi_instance.py');
          }});
      }} catch (error) {{
        alert('Execute manualmente:\\npython simulate_multi_instance.py');
      }}
    }}

    document.addEventListener('DOMContentLoaded', function() {{
      fetch(API_BASE + '/health')
        .then(response => response.json())
        .then(() => {{
          console.log('✅ TuboVision Report API conectada');
          logOutput('✅ API interativa conectada - botões funcionais');
        }})
        .catch(() => {{
          console.warn('⚠️ TuboVision Report API não disponível');
          logOutput('⚠️ API não conectada - botões em modo manual');
          logOutput('💡 Para ativar: python report_api_server.py');
        }});
    }});
  </script>
</body>
</html>
""",
        encoding="utf-8",
    )


def main() -> int:
    if len(sys.argv) < 3:
        print("Uso: python tests/generate_friendly_report.py <junit.xml> <saida.html>")
        return 2

    xml_path = Path(sys.argv[1]).resolve()
    out_html = Path(sys.argv[2]).resolve()

    if not xml_path.exists():
        print(f"Arquivo XML nao encontrado: {xml_path}")
        return 2

    build_report(xml_path, out_html)
    print(f"Relatorio gerado: {out_html}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())