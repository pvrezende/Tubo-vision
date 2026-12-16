/**
 * API CONFIGURATION & DATA REPOSITORY
 * Dashboard TuboVision
 *
 * API principal 8000:
 * - resumo;
 * - gráfico;
 * - inspeções;
 * - evidências;
 * - dados produtivos.
 *
 * Backend-middleware 8001:
 * - modelos criados na inspeção;
 * - modelo ativo atual selecionado no sistema de inspeção;
 * - sincronização dashboard <-> app.py.
 * - galeria de evidências por pasta.
 *
 * Atualizado para:
 * - filtro por modelo;
 * - busca correta dos modelos criados;
 * - remoção de linha/esteira da lista de modelos;
 * - proteção para não confundir ID/hash com modelo;
 * - busca do modelo ativo no backend-middleware quando disponível;
 * - fallback pela API 8000 quando o middleware 8001 estiver desligado;
 * - redução de erros repetidos no console quando localhost:8001 estiver offline;
 * - compatibilidade com DashboardPage.jsx e InspectionsTable.jsx;
 * - correção do erro 422 removendo configured_only/active_only,
 *   limitando limit em 500 e adicionando fallback sem since_hours;
 * - botão "Ver" agora abre a galeria da pasta:
 *   /evidences-view/DATA/MODELO/ok ou /evidences-view/DATA/MODELO/ng;
 * - export buildEvidenceFolderUrl adicionada para compatibilidade com InspectionsTable.jsx;
 * - integração da Etapa 3 com o Console Operacional;
 * - consumo de /api/dashboard/operational, /api/runtime/lines e novos KPIs;
 * - API 8000 passa a ser a fonte principal do estado das linhas;
 * - middleware 8001 permanece apenas como fallback legado.
 */

const isDev = import.meta.env.DEV;

export function getProductionReport({start, end, turno}) {
  return fetchJson(`/api/production-report?${new URLSearchParams({start,end,turno})}`)
}

export function getEngineering() { return fetchJson('/api/engineering') }
export function getEngineeringHistory() { return fetchJson('/api/engineering/history') }
export async function saveEngineering(data) {
  const response = await fetch(`${apiBase()}/api/engineering`, {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
  })
  const result = await response.json()
  if (!response.ok) throw new Error(typeof result.detail==='string' ? result.detail : 'Verifique os campos obrigatórios e seus valores.')
  return result
}

export function getProductionShifts() {
  return fetchJson('/api/production-shifts');
}

export function getSideSummary({date, turno = 'todos', model = '', side}) {
  const params = new URLSearchParams({date, turno: turno || 'todos', side})
  if (model) params.set('model', model)
  return fetchJson(`/api/dashboard/summary?${params}`)
}

export async function getInspectionPage({date, page = 1, side = '', model = '', turno = '', resetAt = '', result = ''}) {
  const params = new URLSearchParams({date, page: String(page), page_size: '50'})
  if (result) params.set('result', result)
  if (side) params.set('side', side)
  if (model) params.set('model', model)
  if (turno && turno !== 'AUTO') params.set('turno', turno)
  if (resetAt) params.set('reset_after', resetAt)
  const data = await fetchJson(`/api/inspection-pages?${params}`)
  return {...data, items: data.items.map(normalizeInspection)}
}

/**
 * Detecta automaticamente o IP/host usado para abrir a dashboard.
 *
 * Exemplo:
 * - PC:      http://localhost:8082        -> API em http://localhost:8000
 * - TV:      http://192.168.0.85:8082     -> API em http://192.168.0.85:8000
 * - Celular: http://192.168.0.85:8082     -> API em http://192.168.0.85:8000
 *
 * Assim, quando trocar de PC, não precisa fixar IP no código.
 */
function getDashboardHost() {
  if (typeof window !== 'undefined' && window.location && window.location.hostname) {
    return window.location.hostname;
  }

  return 'localhost';
}

function buildBaseUrl(port) {
  const protocol =
    typeof window !== 'undefined' && window.location && window.location.protocol
      ? window.location.protocol
      : 'http:';

  return `${protocol}//${getDashboardHost()}:${port}`;
}

/**
 * API principal do projeto.
 * Porta padrão: 8000.
 *
 * Pode ser sobrescrita via .env:
 * VITE_API_BASE_URL=http://IP_DO_PC:8000
 */
function apiBase() {
  return import.meta.env.VITE_API_BASE_URL || buildBaseUrl(8000);
}

/**
 * Backend-middleware.
 * Porta padrão: 8001.
 *
 * Usado para:
 * - /api/models
 * - /api/current-model
 * - /api/vision/current-state
 * - /evidences
 * - /evidences-view
 *
 * Pode ser sobrescrito via .env:
 * VITE_MIDDLEWARE_BASE_URL=http://IP_DO_PC:8001
 *
 * Importante:
 * se o middleware estiver desligado, a dashboard continua funcionando
 * com fallback pela API 8000 e pelas inspeções.
 */
function middlewareBase() {
  return import.meta.env.VITE_MIDDLEWARE_BASE_URL || buildBaseUrl(8001);
}

/**
 * Controle de backoff do middleware.
 *
 * Isso evita que a dashboard fique tentando acessar a porta 8001
 * a cada refresh quando o backend-middleware estiver desligado.
 */
const MIDDLEWARE_RETRY_INTERVAL_MS = 60 * 1000;
let middlewareOfflineUntil = 0;
let middlewareWarningShown = false;

function canTryMiddleware() {
  return Date.now() >= middlewareOfflineUntil;
}

function markMiddlewareOffline() {
  middlewareOfflineUntil = Date.now() + MIDDLEWARE_RETRY_INTERVAL_MS;

  if (!middlewareWarningShown) {
    middlewareWarningShown = true;
    console.warn(
      '[Dashboard] Backend-middleware 8001 não está respondendo. ' +
      'A dashboard seguirá funcionando com fallback pela API 8000. ' +
      'Para modelo ativo/evidências via middleware, rode pelo Docker ou use: python -m uvicorn main:app --reload --port 8001'
    );
  }
}

function markMiddlewareOnline() {
  middlewareOfflineUntil = 0;
  middlewareWarningShown = false;
}

function buildUrl(path, useMiddleware = false) {
  if (!path.startsWith('/')) path = '/' + path;
  const base = useMiddleware ? middlewareBase() : apiBase();
  return `${base}${path}`;
}

async function fetchJson(path, useMiddleware = false) {
  if (useMiddleware && !canTryMiddleware()) {
    throw new Error('MIDDLEWARE_BACKOFF');
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), path === '/api/runtime/lines' ? 5000 : 30000);
  try {
    const res = await fetch(buildUrl(path, useMiddleware), {cache: 'no-store', signal: controller.signal});

    if (!res.ok) {
      throw new Error(`HTTP ${res.status} em ${path}`);
    }

    if (useMiddleware) {
      markMiddlewareOnline();
    }

    return await res.json();
  } catch (err) {
    if (useMiddleware) {
      markMiddlewareOffline();
    }

    throw err;
  } finally {
    clearTimeout(timer);
  }
}

function normalizeModelText(value) {
  if (value === undefined || value === null) return '';
  return String(value).trim();
}

export function calcularResultadoConsolidado(flow_result, capilar_result) {
  if (flow_result === 'APROVADO' && capilar_result === 'APROVADO') return 'APROVADO';
  if (flow_result === 'REPROVADO' || capilar_result === 'REPROVADO') return 'REPROVADO';
  return 'PENDENTE';
}

export function normalizeResult(value, fallback = 'PENDENTE') {
  const normalized = String(value || fallback).trim().toUpperCase();

  if (normalized === 'OK') return 'APROVADO';
  if (normalized === 'NG') return 'REPROVADO';

  if (['APROVADO', 'REPROVADO', 'PENDENTE'].includes(normalized)) {
    return normalized;
  }

  return fallback;
}

export function isValidDashboardModel(value) {
  const text = normalizeModelText(value);
  if (!text) return false;

  const upper = text.toUpperCase();

  const blockedExactValues = [
    'APROVADO',
    'REPROVADO',
    'PENDENTE',
    'OK',
    'NG',
    'ONLINE',
    'OFFLINE',
    'TRUE',
    'FALSE',
    'NULL',
    'UNDEFINED',
    'SISTEMA OK',
    'SISTEMA_OK',
    'AGUARDANDO',
    'AGUARDANDO TESTE',
    'LINHA_1',
    'LINHA_2',
    'LINHA_3',
    'ESTEIRA_1',
    'ESTEIRA_2',
    'ESTEIRA_3',
  ];

  if (blockedExactValues.includes(upper)) {
    return false;
  }

  if (/linha\s*\d+/i.test(text) && /esteira\s*\d+/i.test(text)) {
    return false;
  }

  if (/^linha\s*\d+$/i.test(text)) {
    return false;
  }

  if (/^esteira\s*\d+$/i.test(text)) {
    return false;
  }

  if (/^[a-f0-9]{12,}$/i.test(text)) {
    return false;
  }

  if (/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(text)) {
    return false;
  }

  if (/^\d{2,8}$/.test(text)) {
    return true;
  }

  if (/^(?=.*[A-Za-zÀ-ÿ])(?=.*\d)[A-Za-zÀ-ÿ0-9 _-]{2,30}$/.test(text)) {
    return true;
  }

  return false;
}

export function extractInspectionModel(insp = {}) {
  const direct =
    insp.modelo ??
    insp.model ??
    insp.model_name ??
    insp.capilar_model ??
    insp.capilar_modelo ??
    insp.reference_model ??
    insp.codigo_modelo ??
    insp.modelo_ativo ??
    insp.active_model ??
    insp.activeModel ??
    insp.selected_model ??
    insp.selectedModel ??
    insp.current_model ??
    insp.currentModel;

  if (isValidDashboardModel(direct)) {
    return normalizeModelText(direct);
  }

  const itemId = insp.item_id ?? insp.itemId ?? insp.id_item ?? '';
  const value = normalizeModelText(itemId);

  if (!value) return '';

  const idx = value.indexOf('_');
  const modelFromItem = idx > 0 ? value.slice(0, idx) : value;

  if (isValidDashboardModel(modelFromItem)) {
    return modelFromItem;
  }

  return '';
}

export function extractActiveModelFromPayload(payload) {
  const preferredKeys = [
    'modelo_ativo',
    'active_model',
    'activeModel',
    'modelo',
    'model',
    'model_name',
    'selected_model',
    'selectedModel',
    'current_model',
    'currentModel',
    'capilar_model',
    'capilar_modelo',
    'codigo_modelo',
  ];

  function scan(value, depth = 0) {
    if (!value || depth > 6) return '';

    if (Array.isArray(value)) {
      for (const item of value) {
        const found = scan(item, depth + 1);
        if (found) return found;
      }

      return '';
    }

    if (typeof value === 'object') {
      for (const key of preferredKeys) {
        if (Object.prototype.hasOwnProperty.call(value, key)) {
          const possibleModel = value[key];

          if (isValidDashboardModel(possibleModel)) {
            return normalizeModelText(possibleModel);
          }
        }
      }

      if (value.item_id || value.itemId || value.id_item) {
        const modelFromInspection = extractInspectionModel(value);

        if (isValidDashboardModel(modelFromInspection)) {
          return modelFromInspection;
        }
      }

      for (const key of Object.keys(value)) {
        const found = scan(value[key], depth + 1);
        if (found) return found;
      }
    }

    return '';
  }

  return scan(payload);
}

export function getInspectionTimestamp(insp = {}) {
  return (
    insp.timestamp_fim ||
    insp.timestamp_inicio ||
    insp.created_at ||
    insp.updated_at ||
    insp.data_hora ||
    insp.datetime ||
    insp.timestamp ||
    ''
  );
}

export function isSameDate(insp = {}, date = '') {
  if (!date) return true;

  const timestamp = getInspectionTimestamp(insp);
  if (!timestamp) return false;

  const d = new Date(timestamp);

  if (Number.isNaN(d.getTime())) {
    return String(timestamp).startsWith(date);
  }

  const tzOffset = d.getTimezoneOffset() * 60000;
  const localISO = new Date(d.getTime() - tzOffset).toISOString().slice(0, 10);

  return localISO === date;
}

export function isSameTurno(insp = {}, turno = '') {
  if (!turno) return true;
  return String(insp.turno ?? '') === String(turno);
}

export function isSameModel(insp = {}, model = '') {
  const selected = normalizeModelText(model);
  if (!selected) return true;

  return extractInspectionModel(insp) === selected;
}

export function normalizeInspection(insp = {}) {
  const testeCapilar = normalizeResult(
    insp.capilar_result || insp.resultado || insp.teste_capilar,
    'PENDENTE'
  );

  const testeVazao = normalizeResult(
    insp.flow_result || insp.teste_vazao,
    'PENDENTE'
  );

  const resultadoFinal = calcularResultadoConsolidado(testeVazao, testeCapilar);
  const modelo = extractInspectionModel(insp);

  return {
    ...insp,
    modelo,
    teste_vazao: testeVazao,
    teste_capilar: testeCapilar,
    resultado_final: resultadoFinal,
  };
}

export function filterInspections(inspections = [], filters = {}) {
  const {
    date = '',
    turno = '',
    model = '',
    selectedModel = '',
    status = '',
    resetAfter = '',
    resetAt = '',
  } = filters;

  const modelFilter = model || selectedModel || '';
  const resetValue = resetAfter || resetAt || '';
  const resetTime = resetValue ? new Date(resetValue).getTime() : 0;

  return (Array.isArray(inspections) ? inspections : []).filter((insp) => {
    if (date && !isSameDate(insp, date)) return false;
    if (turno && !isSameTurno(insp, turno)) return false;
    if (modelFilter && !isSameModel(insp, modelFilter)) return false;

    if (status) {
      const finalStatus = normalizeResult(insp.resultado_final, 'PENDENTE');
      if (finalStatus !== String(status).toUpperCase()) return false;
    }

    if (resetTime > 0) {
      const timestamp = getInspectionTimestamp(insp);
      const inspTime = timestamp ? new Date(timestamp).getTime() : 0;

      if (!inspTime || Number.isNaN(inspTime) || inspTime < resetTime) {
        return false;
      }
    }

    return true;
  });
}

export function filterInspectionsByDashboard(inspections = [], filters = {}) {
  return filterInspections(inspections, filters);
}

export function buildSummaryFromInspections(inspections = [], linhasAtivas = 1) {
  const rows = Array.isArray(inspections) ? inspections : [];

  const visaoAprovado = rows.filter(
    (insp) => normalizeResult(insp.teste_capilar) === 'APROVADO'
  ).length;

  const visaoReprovado = rows.filter(
    (insp) => normalizeResult(insp.teste_capilar) === 'REPROVADO'
  ).length;

  const vazaoAprovado = rows.filter(
    (insp) => normalizeResult(insp.teste_vazao) === 'APROVADO'
  ).length;

  const vazaoReprovado = rows.filter(
    (insp) => normalizeResult(insp.teste_vazao) === 'REPROVADO'
  ).length;

  const vazaoPendente = rows.filter(
    (insp) => normalizeResult(insp.teste_vazao) === 'PENDENTE'
  ).length;

  const finalAprovado = rows.filter(
    (insp) => normalizeResult(insp.resultado_final) === 'APROVADO'
  ).length;

  const finalReprovado = rows.filter(
    (insp) => normalizeResult(insp.resultado_final) === 'REPROVADO'
  ).length;

  const finalPendente = rows.filter(
    (insp) => normalizeResult(insp.resultado_final) === 'PENDENTE'
  ).length;

  const visaoTotal = visaoAprovado + visaoReprovado;
  const vazaoTotal = vazaoAprovado + vazaoReprovado + vazaoPendente;
  const finalTotal = finalAprovado + finalReprovado + finalPendente;

  const visaoEficiencia = visaoTotal > 0 ? (visaoAprovado / visaoTotal) * 100 : 0;
  const vazaoEficiencia = vazaoTotal > 0 ? (vazaoAprovado / vazaoTotal) * 100 : 0;
  const finalEficiencia = finalTotal > 0 ? (finalAprovado / finalTotal) * 100 : 0;

  return {
    aprovado: visaoAprovado,
    reprovado_visao: visaoReprovado,
    reprovado_vazao: vazaoReprovado,
    reprovado: visaoReprovado + vazaoReprovado,
    pendente: vazaoPendente,
    total: visaoTotal,
    eficiencia: visaoEficiencia,
    linhas_ativas: linhasAtivas,

    visao_aprovado: visaoAprovado,
    visao_reprovado: visaoReprovado,
    visao_total: visaoTotal,
    visao_eficiencia: visaoEficiencia,

    vazao_aprovado: vazaoAprovado,
    vazao_reprovado: vazaoReprovado,
    vazao_pendente: vazaoPendente,
    vazao_total: vazaoTotal,
    vazao_eficiencia: vazaoEficiencia,

    final_aprovado: finalAprovado,
    final_reprovado: finalReprovado,
    final_pendente: finalPendente,
    final_total: finalTotal,
    final_eficiencia: finalEficiencia,
  };
}

export function buildKpisFromInspections(inspections = [], linhasAtivas = 1) {
  return buildSummaryFromInspections(inspections, linhasAtivas);
}

export function buildHourlyFromInspections(inspections = []) {
  const map = new Map();

  (Array.isArray(inspections) ? inspections : []).forEach((insp) => {
    const timestamp = getInspectionTimestamp(insp);
    const d = timestamp ? new Date(timestamp) : null;

    if (!d || Number.isNaN(d.getTime())) return;

    const hour = `${String(d.getHours()).padStart(2, '0')}:00`;

    if (!map.has(hour)) {
      map.set(hour, {
        hour,
        hora: hour,
        horario_exato: hour,
        aprovado: 0,
        reprovado: 0,
        total: 0,
        eficiencia: 0,
      });
    }

    const row = map.get(hour);
    const result = normalizeResult(insp.teste_capilar || insp.resultado_final, 'PENDENTE');

    if (result === 'APROVADO') row.aprovado += 1;
    if (result === 'REPROVADO') row.reprovado += 1;

    row.total = row.aprovado + row.reprovado;
    row.eficiencia = row.total > 0 ? (row.aprovado / row.total) * 100 : 0;
  });

  return Array.from(map.values()).sort((a, b) => a.hour.localeCompare(b.hour));
}

export function getAvailableModelsFromInspections(inspections = []) {
  const set = new Set();

  (Array.isArray(inspections) ? inspections : []).forEach((insp) => {
    const model = extractInspectionModel(insp);
    if (isValidDashboardModel(model)) set.add(model);
  });

  return Array.from(set).sort((a, b) =>
    String(a).localeCompare(String(b), 'pt-BR', { numeric: true })
  );
}

function extractModelsFromPayload(payload) {
  const models = new Set();

  function addModel(value) {
    const model = normalizeModelText(value);

    if (isValidDashboardModel(model)) {
      models.add(model);
    }
  }

  function scan(value, depth = 0) {
    if (!value || depth > 6) return;

    if (Array.isArray(value)) {
      value.forEach((item) => scan(item, depth + 1));
      return;
    }

    if (typeof value === 'object') {
      const possibleKeys = [
        'modelo',
        'model',
        'model_name',
        'codigo_modelo',
        'capilar_model',
        'capilar_modelo',
        'modelo_ativo',
        'active_model',
        'selected_model',
        'selectedModel',
        'current_model',
        'currentModel',
      ];

      for (const key of possibleKeys) {
        if (Object.prototype.hasOwnProperty.call(value, key)) {
          addModel(value[key]);
        }
      }

      for (const key of Object.keys(value)) {
        scan(value[key], depth + 1);
      }
    }
  }

  scan(payload);

  return Array.from(models).sort((a, b) =>
    String(a).localeCompare(String(b), 'pt-BR', { numeric: true })
  );
}

export function getAvailableModels(inspections = []) {
  return getAvailableModelsFromInspections(inspections);
}


export function normalizeRuntimeLine(line = {}) {
  const status = String(line.status || (line.online ? 'ONLINE' : 'OFFLINE'))
    .trim()
    .toUpperCase();

  const cameraStatus = String(
    line.camera_status || line.cameraStatus || (line.online ? 'ONLINE' : 'OFFLINE')
  )
    .trim()
    .toUpperCase();

  return {
    ...line,
    instance_id: line.instance_id || line.instanceId || '',
    line_number: Number(line.line_number ?? line.lineNumber ?? 0) || null,
    line_name: line.line_name || line.lineName || line.name || '',
    side: String(line.side || line.lado || '').trim().toUpperCase(),
    status,
    online: line.online === true || status === 'ONLINE',
    active_model:
      line.active_model ||
      line.modelo_ativo ||
      line.selected_model ||
      line.model ||
      '',
    available_models: Array.isArray(line.available_models)
      ? line.available_models
      : Array.isArray(line.models)
        ? line.models
        : [],
    camera_status: cameraStatus,
    camera_id: line.camera_id || line.cameraId || '',
    camera_index:
      line.camera_index === null || line.camera_index === undefined
        ? null
        : Number(line.camera_index),
    camera_fps:
      line.camera_fps === null || line.camera_fps === undefined
        ? null
        : Number(line.camera_fps),
    last_frame_at: line.last_frame_at || line.lastFrameAt || '',
    reconnect_count: Number(line.reconnect_count ?? line.reconnectCount ?? 0),
    last_inspection_at:
      line.last_inspection_at ||
      line.lastInspectionAt ||
      line.last_update ||
      '',
    operator_id: line.operator_id || line.operatorId || '',
    operator_name: line.operator_name || line.operatorName || '',
    machine_ip: line.machine_ip || line.machineIp || '',
    started_at: line.started_at || line.startedAt || '',
    updated_at: line.updated_at || line.updatedAt || line.last_seen || '',
  };
}

export function normalizeOperationalPayload(payload = {}) {
  const kpis = payload.kpis || {};
  const current = payload.current || {};
  const lines = Array.isArray(payload.lines)
    ? payload.lines.map(normalizeRuntimeLine)
    : [];

  const total = Number(kpis.total_tested ?? kpis.total ?? 0);
  const aprovado = Number(kpis.vision_ok ?? kpis.ok ?? kpis.aprovado ?? 0);
  const reprovado = Number(kpis.vision_ng ?? kpis.ng ?? kpis.reprovado ?? 0);
  const eficiencia = Number(
    kpis.vision_efficiency ??
    kpis.efficiency ??
    kpis.eficiencia ??
    (total > 0 ? (aprovado / total) * 100 : 0)
  );

  return {
    ...payload,
    kpis: {
      ...kpis,
      total_tested: total,
      vision_ok: aprovado,
      vision_ng: reprovado,
      vision_efficiency: eficiencia,
      ok_rate: Number(kpis.ok_rate ?? eficiencia),
      ng_rate: Number(
        kpis.ng_rate ?? (total > 0 ? (reprovado / total) * 100 : 0)
      ),
      average_confidence: Number(kpis.average_confidence ?? 0),
      average_inspection_ms: Number(kpis.average_inspection_ms ?? 0),
      online_lines: Number(
        kpis.online_lines ?? lines.filter((line) => line.online).length
      ),
      configured_lines: Number(kpis.configured_lines ?? lines.length),
    },
    current: {
      ...current,
      active_model: current.active_model || '',
      last_inspection_at: current.last_inspection_at || '',
      last_result: normalizeResult(current.last_result, 'PENDENTE'),
      last_instance_id: current.last_instance_id || '',
    },
    lines,
  };
}

export function buildOperationalFallback(inspections = [], lines = []) {
  const normalizedRows = (Array.isArray(inspections) ? inspections : []).map(
    normalizeInspection
  );
  const normalizedLines = (Array.isArray(lines) ? lines : []).map(
    normalizeRuntimeLine
  );
  const summary = buildSummaryFromInspections(
    normalizedRows,
    normalizedLines.filter((line) => line.online).length || 1
  );

  const confidences = normalizedRows
    .map((row) => Number(row.confidence))
    .filter((value) => Number.isFinite(value));

  const durations = normalizedRows
    .map((row) => Number(row.inspection_duration_ms))
    .filter((value) => Number.isFinite(value));

  const latest = [...normalizedRows].sort((a, b) => {
    const aTime = new Date(getInspectionTimestamp(a) || 0).getTime();
    const bTime = new Date(getInspectionTimestamp(b) || 0).getTime();
    return bTime - aTime;
  })[0];

  return normalizeOperationalPayload({
    kpis: {
      total_tested: summary.visao_total,
      vision_ok: summary.visao_aprovado,
      vision_ng: summary.visao_reprovado,
      vision_efficiency: summary.visao_eficiencia,
      average_confidence:
        confidences.length > 0
          ? (confidences.reduce((sum, value) => sum + value, 0) /
              confidences.length) *
            100
          : 0,
      average_inspection_ms:
        durations.length > 0
          ? durations.reduce((sum, value) => sum + value, 0) /
            durations.length
          : 0,
      online_lines: normalizedLines.filter((line) => line.online).length,
      configured_lines: normalizedLines.length,
    },
    current: {
      active_model: latest ? extractInspectionModel(latest) : '',
      last_inspection_at: latest ? getInspectionTimestamp(latest) : '',
      last_result: latest
        ? normalizeResult(latest.teste_capilar || latest.resultado)
        : 'PENDENTE',
      last_instance_id: latest?.instance_id || '',
    },
    lines: normalizedLines,
  });
}

const RESET_STORAGE_KEY = 'tubovision_dashboard_resets';

function loadResetMap() {
  try {
    const raw = localStorage.getItem(RESET_STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

function saveResetMap(map) {
  localStorage.setItem(RESET_STORAGE_KEY, JSON.stringify(map || {}));
}

export function buildResetKey({ date = '', turno = '', model = '', selectedModel = '' } = {}) {
  const modelValue = model || selectedModel || '';
  return `${date || 'all'}|${turno || 'all'}|${modelValue || 'all'}`;
}

export function getDashboardReset({ date = '', turno = '', model = '', selectedModel = '' } = {}) {
  const map = loadResetMap();
  return map[buildResetKey({ date, turno, model, selectedModel })] || '';
}

export function setDashboardReset({ date = '', turno = '', model = '', selectedModel = '' } = {}) {
  const map = loadResetMap();
  const key = buildResetKey({ date, turno, model, selectedModel });

  map[key] = new Date().toISOString();
  saveResetMap(map);

  return map[key];
}

export function clearDashboardReset({ date = '', turno = '', model = '', selectedModel = '' } = {}) {
  const map = loadResetMap();
  const key = buildResetKey({ date, turno, model, selectedModel });

  delete map[key];
  saveResetMap(map);
}

export async function getRuntimeLines() {
  try {
    const rows = await fetchJson('/api/runtime/lines');
    return (Array.isArray(rows) ? rows : []).map(normalizeRuntimeLine);
  } catch (err) {
    console.error('Erro no getRuntimeLines:', err);

    try {
      const payload = await fetchJson('/api/active-instances');
      return (payload.instances || []).map(normalizeRuntimeLine);
    } catch {
      return [];
    }
  }
}

export async function getActiveLineCount() {
  const lines = await getRuntimeLines();
  const onlineCount = lines.filter((line) => line.online).length;

  if (onlineCount > 0) return onlineCount;
  if (lines.length > 0) return lines.length;

  return 1;
}

export async function getOperationalDashboard({
  date,
  turno = 'todos',
  instanceId = '',
  model = '',
  side = '',
} = {}) {
  const params = new URLSearchParams({
    date,
    turno: turno || 'todos',
  });

  if (instanceId) params.set('instance_id', instanceId);
  if (model) params.set('model', model);
  if (side) params.set('side', side);

  try {
    const payload = await fetchJson(
      `/api/dashboard/operational?${params.toString()}`
    );
    return normalizeOperationalPayload(payload);
  } catch (err) {
    console.error('Erro no getOperationalDashboard:', err);

    const [inspections, lines] = await Promise.all([
      getInspections({
        limit: 500,
        instanceId,
        sinceHours: 72,
        date,
        turno: turno === 'todos' ? '' : turno,
        model,
      }),
      getRuntimeLines(),
    ]);

    return buildOperationalFallback(inspections, lines);
  }
}

export async function getQualityDashboard({
  date,
  turno = 'todos',
  instanceId = '',
  model = '',
  side = '',
} = {}) {
  const params = new URLSearchParams({
    date,
    turno: turno || 'todos',
  });

  if (instanceId) params.set('instance_id', instanceId);
  if (model) params.set('model', model);
  if (side) params.set('side', side);

  try {
    return await fetchJson(`/api/dashboard/quality?${params.toString()}`);
  } catch (err) {
    console.error('Erro no getQualityDashboard:', err);
    return {
      date,
      turno,
      kpis: {},
      failure_reasons: [],
      model_ranking: [],
    };
  }
}

export async function getExecutiveDashboard({
  date,
  turno = 'todos',
} = {}) {
  const params = new URLSearchParams({
    date,
    turno: turno || 'todos',
  });

  try {
    return await fetchJson(`/api/dashboard/executive?${params.toString()}`);
  } catch (err) {
    console.error('Erro no getExecutiveDashboard:', err);
    return {
      date,
      turno,
      kpis: {},
      critical_model: null,
      line_comparison: { lines: [], efficiency_difference: 0, attention: false },
      alerts: [],
      alert_count: 0,
      recommended_action: 'Dados operacionais indisponíveis.',
    };
  }
}

export async function getSummary(
  date,
  turno,
  instanceId = '',
  model = '',
  side = ''
) {
  try {
    const operational = await getOperationalDashboard({
      date,
      turno,
      instanceId,
      model,
      side,
    });

    const kpis = operational.kpis || {};

    return {
      aprovado: Number(kpis.vision_ok ?? 0),
      reprovado_visao: Number(kpis.vision_ng ?? 0),
      reprovado_vazao: 0,
      reprovado: Number(kpis.vision_ng ?? 0),
      pendente: 0,
      total: Number(kpis.total_tested ?? 0),
      eficiencia: Number(kpis.vision_efficiency ?? 0),
      linhas_ativas: Number(kpis.online_lines ?? 0),

      visao_aprovado: Number(kpis.vision_ok ?? 0),
      visao_reprovado: Number(kpis.vision_ng ?? 0),
      visao_total: Number(kpis.total_tested ?? 0),
      visao_eficiencia: Number(kpis.vision_efficiency ?? 0),

      vazao_aprovado: 0,
      vazao_reprovado: 0,
      vazao_pendente: 0,
      vazao_total: 0,
      vazao_eficiencia: 0,

      final_aprovado: Number(kpis.vision_ok ?? 0),
      final_total: Number(kpis.total_tested ?? 0),
      final_eficiencia: Number(kpis.vision_efficiency ?? 0),

      average_confidence: Number(kpis.average_confidence ?? 0),
      average_inspection_ms: Number(kpis.average_inspection_ms ?? 0),
      configured_lines: Number(kpis.configured_lines ?? 0),
      operational,
    };
  } catch (err) {
    console.error('Erro no getSummary:', err);
    return buildSummaryFromInspections([], 1);
  }
}

export async function getHourly(date, turno, instanceId = '', model = '', side = '') {
  try {
    const params = new URLSearchParams({ date, turno });

    if (instanceId) {
      params.set('instance_id', instanceId);
    }
    if (model) {
      params.set('model', model);
    }
    if (side) {
      params.set('side', side);
    }

    const rows = await fetchJson(`/api/dashboard/hourly?${params.toString()}`);

    if (!Array.isArray(rows)) return [];

    return rows.map((row) => ({
      hour: row.hora,
      hora: row.hora,
      horario_exato: row.horario_exato,
      aprovado: Number(row.aprovado ?? 0),
      reprovado: Number(row.reprovado ?? 0),
      total: Number(row.total ?? 0),
      eficiencia: Number(row.eficiencia ?? 0),
    }));
  } catch (err) {
    console.error('Erro no getHourly:', err);
    return [];
  }
}

export async function getInspectionsConsolidated(limit = 50, instanceId = '', sinceHours = 48) {
  // A API retorna 422 quando o limit é muito alto, exemplo: 1500.
  // Por isso, a dashboard limita para no máximo 500 registros por consulta.
  const safeLimit = Math.min(Number(limit) || 50, 500);

  try {
    const params = new URLSearchParams({
      limit: String(safeLimit),
      since_hours: String(sinceHours),
    });

    if (instanceId) {
      params.set('instance_id', instanceId);
    }

    const inspections = await fetchJson(`/api/inspections?${params.toString()}`);

    return (Array.isArray(inspections) ? inspections : []).map(normalizeInspection);
  } catch (err) {
    console.error('Erro no getInspectionsConsolidated com since_hours:', err);

    // Fallback: algumas versões da API não aceitam since_hours.
    // Se isso acontecer, tenta novamente usando somente limit.
    try {
      const params = new URLSearchParams({
        limit: String(safeLimit),
      });

      if (instanceId) {
        params.set('instance_id', instanceId);
      }

      const inspections = await fetchJson(`/api/inspections?${params.toString()}`);

      return (Array.isArray(inspections) ? inspections : []).map(normalizeInspection);
    } catch (fallbackErr) {
      console.error('Erro no fallback getInspectionsConsolidated:', fallbackErr);
      return [];
    }
  }
}

export async function getInspections(options = {}) {
  const {
    limit = 50,
    instanceId = '',
    sinceHours = 48,
    date = '',
    turno = '',
    model = '',
    selectedModel = '',
    status = '',
    resetAfter = '',
    resetAt = '',
  } = options;

  const rows = await getInspectionsConsolidated(limit, instanceId, sinceHours);

  return filterInspections(rows, {
    date,
    turno,
    model,
    selectedModel,
    status,
    resetAfter,
    resetAt,
  });
}

export async function getModels({ date = '' } = {}) {
  if (date) {
    // A consulta agregada inclui todo o dia, sem o limite da tabela de inspeções.
    const params = new URLSearchParams({ date, turno: 'todos' });
    const payload = await fetchJson(`/api/dashboard/model-ranking?${params}`);
    const rows = Array.isArray(payload.models) ? payload.models : [];
    const models = rows
      .filter((row) => Number(row.total) > 0)
      .map((row) => String(row.model || '').trim())
      .filter(isValidDashboardModel);
    return Array.from(new Set(models)).sort((a, b) =>
      a.localeCompare(b, 'pt-BR', { numeric: true })
    );
  }

  // Tenta primeiro o backend-middleware, se ele estiver disponível.
  if (canTryMiddleware()) {
    try {
      const payload = await fetchJson('/api/models', true);

      const directModels =
        payload.models ||
        payload.modelos ||
        payload.data ||
        [];

      const models = Array.isArray(directModels)
        ? directModels.filter(isValidDashboardModel)
        : extractModelsFromPayload(payload);

      return Array.from(new Set(models)).sort((a, b) =>
        String(a).localeCompare(String(b), 'pt-BR', { numeric: true })
      );
    } catch {
      // Segue para fallback pelas inspeções.
    }
  }

  // Fallback: tenta buscar modelos pelas inspeções antigas/atuais na API 8000.
  try {
    const rows = await getInspectionsConsolidated(500, '', 24 * 30);
    return getAvailableModelsFromInspections(rows);
  } catch {
    return [];
  }
}

export async function getConfiguredInstances() {
  try {
    const payload = await fetchJson('/api/instances');
    return payload.instances || [];
  } catch (err) {
    console.error('Erro no getConfiguredInstances:', err);
    return [];
  }
}

export async function getInstances() {
  const instances = await getConfiguredInstances();

  return {
    instances,
  };
}

export async function getActiveInstances() {
  try {
    const payload = await fetchJson('/api/active-instances');
    return payload.instances || [];
  } catch (err) {
    console.error('Erro no getActiveInstances:', err);
    return [];
  }
}

export async function getCurrentModelFromSystem(instanceId = '') {
  if (!canTryMiddleware()) {
    return '';
  }

  const params = new URLSearchParams();
  if (instanceId) params.set('instance_id', instanceId);

  const qs = params.toString() ? `?${params.toString()}` : '';

  // Usa somente a rota principal para evitar várias tentativas repetidas
  // quando o middleware estiver desligado.
  try {
    const payload = await fetchJson(`/api/current-model${qs}`, true);
    const model = extractActiveModelFromPayload(payload);

    if (isValidDashboardModel(model)) {
      return model;
    }
  } catch {
    // Middleware offline ou rota indisponível.
  }

  return '';
}

export async function getCurrentVisionState(instanceId = '') {
  try {
    const lines = await getRuntimeLines();
    const selected = instanceId
      ? lines.find((line) => line.instance_id === instanceId)
      : lines.find((line) => line.online) || lines[0];

    if (selected) {
      return {
        ...selected,
        modelo_ativo: selected.active_model || '',
        active_model: selected.active_model || '',
        model: selected.active_model || '',
        instance_id: selected.instance_id || '',
        linha: selected.line_name || '',
        esteira: selected.side ? `Lado ${selected.side}` : '',
        status: selected.status.toLowerCase(),
      };
    }
  } catch {
    // Segue para o middleware legado.
  }

  if (!canTryMiddleware()) {
    return {
      modelo_ativo: '',
      active_model: '',
      model: '',
      instance_id: '',
      linha: '',
      esteira: '',
      status: 'offline',
      camera_status: 'OFFLINE',
      camera_fps: null,
      updated_at: '',
    };
  }

  const params = new URLSearchParams();
  if (instanceId) params.set('instance_id', instanceId);
  const qs = params.toString() ? `?${params.toString()}` : '';

  try {
    return await fetchJson(`/api/vision/current-state${qs}`, true);
  } catch {
    return {
      modelo_ativo: '',
      active_model: '',
      model: '',
      instance_id: '',
      linha: '',
      esteira: '',
      status: 'offline',
      camera_status: 'OFFLINE',
      camera_fps: null,
      updated_at: '',
    };
  }
}

export async function getQueueStatus(instanceId = '') {
  try {
    const params = new URLSearchParams();

    if (instanceId) {
      params.set('instance_id', instanceId);
    }

    return await fetchJson(`/api/frontend/queue-status?${params.toString()}`);
  } catch (err) {
    console.error('Erro no getQueueStatus:', err);

    return {
      total_na_fila: 0,
      fila_fifo: [],
    };
  }
}

/**
 * Limpa um caminho de evidência para padronizar com "/".
 */
function normalizeEvidencePath(evidencePath) {
  if (!evidencePath) return '';

  return String(evidencePath)
    .replace(/\\/g, '/')
    .replace(/^file:\/*/i, '')
    .replace(/^\/+/, '')
    .trim();
}

/**
 * Extrai a pasta da evidência.
 *
 * Estrutura nova:
 * ai_module/evidences/2026-05-19/2504/ng/arquivo.png
 * evidences/2026-05-19/2504/ng/arquivo.png
 * /evidences/2026-05-19/2504/ng/arquivo.png
 *
 * Retorno:
 * 2026-05-19/2504/ng
 *
 * Compatibilidade com estrutura antiga:
 * ai_module/evidences/ng/2026-05-19/arquivo.png
 *
 * Retorno antigo convertido:
 * 2026-05-19/modelo/ng, quando o modelo puder ser identificado pelo nome do arquivo.
 */
export function extractEvidenceGalleryPath(evidencePath) {
  const cleanPath = normalizeEvidencePath(evidencePath);

  if (!cleanPath) return '';

  const parts = cleanPath.split('/').filter(Boolean);

  if (parts.length < 2) return '';

  const evidencesIndex = parts.findIndex((part) =>
    ['evidences', 'evidencias'].includes(String(part).toLowerCase())
  );

  const relevantParts = evidencesIndex >= 0
    ? parts.slice(evidencesIndex + 1)
    : parts;

  // Estrutura nova:
  // 2026-05-19 / 2504 / ng / arquivo.png
  if (
    relevantParts.length >= 4 &&
    /^\d{4}-\d{2}-\d{2}$/.test(relevantParts[0]) &&
    ['ok', 'ng'].includes(String(relevantParts[2]).toLowerCase())
  ) {
    return [
      relevantParts[0],
      relevantParts[1],
      String(relevantParts[2]).toLowerCase(),
    ].join('/');
  }

  // Estrutura antiga:
  // ng / 2026-05-19 / arquivo.png
  // ok / 2026-05-19 / arquivo.png
  if (
    relevantParts.length >= 3 &&
    ['ok', 'ng'].includes(String(relevantParts[0]).toLowerCase()) &&
    /^\d{4}-\d{2}-\d{2}$/.test(relevantParts[1])
  ) {
    const status = String(relevantParts[0]).toLowerCase();
    const date = relevantParts[1];
    const filename = relevantParts[2] || '';

    // Tenta achar modelo em nomes antigos:
    // 20260519_145425_id83_2504_ng_0.13s_293db6.png
    const modelFromOldName = filename.match(/_id\d+_([^_]+)_(ok|ng)_/i)?.[1];

    if (modelFromOldName && isValidDashboardModel(modelFromOldName)) {
      return [date, modelFromOldName, status].join('/');
    }

    // Se não conseguir descobrir modelo, retorna vazio para evitar abrir pasta errada.
    return '';
  }

  return '';
}

/**
 * Monta URL para a galeria da pasta da evidência.
 *
 * Exemplo:
 * evidence_path = ai_module/evidences/2026-05-19/2504/ng/arquivo.png
 *
 * URL:
 * http://localhost:8001/evidences-view/2026-05-19/2504/ng
 */
export function buildEvidenceGalleryUrl(evidencePath) {
  if (!evidencePath) return '';

  if (/^https?:\/\//i.test(evidencePath)) {
    try {
      const url = new URL(evidencePath);
      const galleryPath = extractEvidenceGalleryPath(url.pathname);

      if (galleryPath) {
        return `${middlewareBase()}/evidences-view/${galleryPath}`;
      }

      return evidencePath;
    } catch {
      return evidencePath;
    }
  }

  const galleryPath = extractEvidenceGalleryPath(evidencePath);

  if (!galleryPath) return '';

  return `${middlewareBase()}/evidences-view/${galleryPath}`;
}

/**
 * Nome usado pelo InspectionsTable.jsx.
 *
 * Esta função abre a galeria da pasta da evidência:
 * /evidences-view/DATA/MODELO/ok
 * /evidences-view/DATA/MODELO/ng
 */
export function buildEvidenceFolderUrl(evidencePath) {
  return buildEvidenceGalleryUrl(evidencePath);
}

/**
 * Mantém compatibilidade com componentes antigos.
 *
 * O InspectionsTable.jsx pode chamar buildEvidenceUrl().
 * Abre a imagem individual da inspeção quando o caminho estiver disponível.
 */
export function buildEvidenceUrl(evidencePath) {
  return buildEvidenceImageUrl(evidencePath);
}

/**
 * Caso em algum momento precise abrir a imagem individual diretamente,
 * esta função preserva o comportamento antigo.
 */
export function buildEvidenceImageUrl(evidencePath) {
  if (!evidencePath) return '';
  if (/^https?:\/\//i.test(evidencePath)) return evidencePath;

  const normalized = String(evidencePath)
    .replace(/\\/g, '/')
    .replace(/^file:\/*/i, '');

  const cleanPath = normalized.replace(/^\/+/, '');

  const evidenceBase = middlewareBase();

  if (normalized.startsWith('/evidences/')) {
    return `${evidenceBase}${normalized}`;
  }

  if (normalized.startsWith('/evidencias/')) {
    return `${evidenceBase}${normalized}`;
  }

  const evidencesIdx = cleanPath.indexOf('evidences/');
  if (evidencesIdx >= 0) {
    return `${evidenceBase}/${cleanPath.slice(evidencesIdx)}`;
  }

  const evidenciasIdx = cleanPath.indexOf('evidencias/');
  if (evidenciasIdx >= 0) {
    return `${evidenceBase}/${cleanPath.slice(evidenciasIdx)}`;
  }

  return '';
}

export function getMachineTimeCurrent(params = {}) {
  const query = new URLSearchParams()
  if (params.instanceId) query.set('instance_id', params.instanceId)
  if (params.side) query.set('side', params.side)
  return fetchJson(`/api/machine-time/current${query.toString() ? `?${query}` : ''}`)
}

export function getMachineTimeSummary({ date, turno = '', instanceId = '', side = '' }) {
  const query = new URLSearchParams({ date })
  if (turno && turno !== 'AUTO') query.set('turno', turno)
  if (instanceId) query.set('instance_id', instanceId)
  if (side) query.set('side', side)
  return fetchJson(`/api/machine-time/summary?${query}`)
}

export function getMachineTimeHistory({ date, turno = '', instanceId = '', side = '', limit = 200 }) {
  const query = new URLSearchParams({ date, limit: String(limit) })
  if (turno && turno !== 'AUTO') query.set('turno', turno)
  if (instanceId) query.set('instance_id', instanceId)
  if (side) query.set('side', side)
  return fetchJson(`/api/machine-time/history?${query}`)
}

export function getMachineStopReasons() {
  return fetchJson('/api/machine-time/stop-reasons')
}

export async function updateMachineStopReason(periodId, reason, detail = '') {
  const response = await fetch(buildUrl(`/api/machine-time/periods/${periodId}/reason`), {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason, detail }),
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    throw new Error(payload.detail || `HTTP ${response.status}`)
  }
  return response.json()
}
