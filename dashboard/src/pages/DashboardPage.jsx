import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Topbar from '../components/Topbar'
import HourlyChart from '../components/HourlyChart'
import InspectionsTable from '../components/InspectionsTable'
import StatusBar from '../components/StatusBar'
import MachineTimeControl from '../components/MachineTimeControl'
import {
  buildKpisFromInspections,
  extractInspectionModel,
  getModels,
  getCurrentModelFromSystem,
  getCurrentVisionState,
  getHourly,
  getInspectionsConsolidated,
  getSummary,
  getActiveLineCount,
  getOperationalDashboard,
  getRuntimeLines,
} from '../api'

const UI = {
  colors: {
    muted: '#64748b',
    success: '#10b981',
    danger: '#ef4444',
    warning: '#f59e0b',
    primary: '#0ea5e9'
  }
}

const RESET_STORAGE_PREFIX = 'tubovision_dashboard_reset_v1'

function getLocalISODate() {
  const now = new Date()
  const tzOffset = now.getTimezoneOffset() * 60000
  return new Date(now.getTime() - tzOffset).toISOString().slice(0, 10)
}

function parseInterval(interval) {
  const [start, end] = interval.split('-')
  const toMins = t => {
    const [h, m] = t.split(':').map(x => parseInt(x, 10))
    return h * 60 + m
  }
  return [toMins(start), toMins(end)]
}

function loadShiftConfig() {
  const stored = localStorage.getItem('shiftConfig')
  if (stored) {
    try {
      return JSON.parse(stored)
    } catch (err) {
      console.error('Erro ao ler configuração de turnos:', err)
    }
  }

  return {
    shift1: '06:00-14:00',
    shift2: '14:00-22:00',
    shift3: '22:00-06:00',
  }
}

function determineTurno(now = new Date()) {
  const cfg = loadShiftConfig()
  const minutes = now.getHours() * 60 + now.getMinutes()
  const intervals = [cfg.shift1, cfg.shift2, cfg.shift3].map(parseInterval)

  for (let i = 0; i < intervals.length; i++) {
    let [start, end] = intervals[i]

    if (end <= start) {
      if (minutes >= start || minutes < end) {
        return String(i + 1)
      }
    } else {
      if (minutes >= start && minutes < end) {
        return String(i + 1)
      }
    }
  }

  return '1'
}

function buildKpisFromHourly(summary, hourlyRows) {
  const rows = Array.isArray(hourlyRows) ? hourlyRows : []

  const hourlyAprovado = rows.reduce((acc, row) => acc + Number(row.aprovado ?? 0), 0)
  const hourlyReprovado = rows.reduce((acc, row) => acc + Number(row.reprovado ?? 0), 0)
  const hourlyTotal = rows.reduce(
    (acc, row) => acc + Number(row.total ?? (Number(row.aprovado ?? 0) + Number(row.reprovado ?? 0))),
    0
  )

  const summaryVisaoTotal = Number(summary.visao_total ?? summary.total ?? 0)
  const shouldUseHourlyFallback = summaryVisaoTotal <= 0 && hourlyTotal > 0

  const visaoAprovado = shouldUseHourlyFallback
    ? hourlyAprovado
    : Number(summary.visao_aprovado ?? summary.aprovado ?? 0)

  const visaoReprovado = shouldUseHourlyFallback
    ? hourlyReprovado
    : Number(summary.visao_reprovado ?? summary.reprovado_visao ?? 0)

  const visaoTotal = shouldUseHourlyFallback
    ? hourlyTotal
    : Number(summary.visao_total ?? summary.total ?? (visaoAprovado + visaoReprovado))

  const visaoEficiencia = visaoTotal > 0
    ? (visaoAprovado / visaoTotal) * 100
    : Number(summary.visao_eficiencia ?? summary.eficiencia ?? 0)

  const pendenteVisao = Number(summary.pendente ?? 0)

  const finalAprovado = Number(summary.final_aprovado ?? 0)
  const finalTotal = Number(summary.final_total ?? 0)
  const finalEficiencia = Number(summary.final_eficiencia ?? 0)

  return {
    aprovado: visaoAprovado,
    reprovado_visao: visaoReprovado,
    pendente: pendenteVisao,
    total: visaoTotal,
    eficiencia: visaoEficiencia,
    linhas_ativas: summary.linhas_ativas ?? 1,

    visao_aprovado: visaoAprovado,
    visao_reprovado: visaoReprovado,
    visao_total: visaoTotal,
    visao_eficiencia: visaoEficiencia,


    final_aprovado: finalAprovado,
    final_total: finalTotal,
    final_eficiencia: finalEficiencia,
    using_hourly_fallback: shouldUseHourlyFallback,
  }
}

function buildResetKey(date, turno, model) {
  return `${RESET_STORAGE_PREFIX}:${date || 'sem-data'}:${turno || 'sem-turno'}:${model || 'todos'}`
}

function readResetAt(date, turno, model) {
  try {
    return localStorage.getItem(buildResetKey(date, turno, model)) || ''
  } catch {
    return ''
  }
}

function getInspectionTimestampRaw(insp = {}) {
  return (
    insp.timestamp_fim ||
    insp.timestamp_inicio ||
    insp.created_at ||
    insp.updated_at ||
    insp.data_hora ||
    insp.datetime ||
    insp.timestamp ||
    ''
  )
}

function parseDashboardDate(value) {
  if (!value) return null

  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value
  }

  const text = String(value).trim()
  if (!text) return null

  // Formato brasileiro vindo da API/tabela:
  // 19/5/2026, 13:42:08
  // 19/05/2026 13:42
  const brMatch = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:,?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?/)
  if (brMatch) {
    const [, dd, mm, yyyy, hh = '0', min = '0', ss = '0'] = brMatch
    const parsed = new Date(
      Number(yyyy),
      Number(mm) - 1,
      Number(dd),
      Number(hh),
      Number(min),
      Number(ss)
    )

    return Number.isNaN(parsed.getTime()) ? null : parsed
  }

  // Formato ISO:
  // 2026-05-19T13:42:08
  // 2026-05-19 13:42:08
  const isoLike = text.replace(' ', 'T')
  const parsed = new Date(isoLike)

  if (!Number.isNaN(parsed.getTime())) {
    return parsed
  }

  return null
}

function toLocalISODate(dateObj) {
  if (!dateObj) return ''

  const tzOffset = dateObj.getTimezoneOffset() * 60000
  return new Date(dateObj.getTime() - tzOffset).toISOString().slice(0, 10)
}

function getInspectionDateKey(insp = {}) {
  const timestamp = getInspectionTimestampRaw(insp)
  const parsed = parseDashboardDate(timestamp)

  if (parsed) {
    return toLocalISODate(parsed)
  }

  const text = String(timestamp || '').trim()

  if (/^\d{4}-\d{2}-\d{2}/.test(text)) {
    return text.slice(0, 10)
  }

  return ''
}

function getInspectionTimeValue(insp = {}) {
  const parsed = parseDashboardDate(getInspectionTimestampRaw(insp))
  return parsed ? parsed.getTime() : 0
}

function getLatestInspectionModel(inspections = [], date = '', turno = '') {
  const rows = (Array.isArray(inspections) ? inspections : [])
    .filter((insp) => {
      const model = extractInspectionModel(insp)
      if (!model) return false
      if (date && getInspectionDateKey(insp) !== date) return false
      if (turno && String(insp.turno ?? '') !== String(turno)) return false
      return true
    })
    .sort((a, b) => getInspectionTimeValue(b) - getInspectionTimeValue(a))

  return rows.length ? extractInspectionModel(rows[0]) : ''
}

function sortModels(models = []) {
  return Array.from(new Set((Array.isArray(models) ? models : []).filter(Boolean))).sort((a, b) =>
    String(a).localeCompare(String(b), 'pt-BR', { numeric: true })
  )
}

function getTurnoFilterValue(autoTurno, turno) {
  // AUTO significa produção do dia inteiro, sem filtrar por turno.
  if (autoTurno || String(turno || '').toUpperCase() === 'AUTO') return ''
  return String(turno || '').trim()
}

function getTurnoStorageKey(autoTurno, turno) {
  return getTurnoFilterValue(autoTurno, turno) || 'DIA_TODO'
}

function getTurnoDisplayLabel(autoTurno, turno) {
  return getTurnoFilterValue(autoTurno, turno) || 'Dia todo'
}

function filterDashboardInspectionsLocal(inspections = [], filters = {}) {
  const {
    date = '',
    turno = '',
    model = '',
    resetAfter = '',
  } = filters

  const selectedModel = String(model || '').trim()
  const resetTime = resetAfter ? getInspectionTimeValue({ timestamp: resetAfter }) : 0

  return (Array.isArray(inspections) ? inspections : []).filter((insp) => {
    if (date && getInspectionDateKey(insp) !== date) return false

    if (turno) {
      const inspTurno = insp.turno ?? insp.shift ?? insp.turno_teste ?? ''
      if (String(inspTurno) && String(inspTurno) !== String(turno)) return false
    }

    if (selectedModel && extractInspectionModel(insp) !== selectedModel) return false

    if (resetTime > 0) {
      const inspTime = getInspectionTimeValue(insp)
      if (!inspTime || inspTime < resetTime) return false
    }

    return true
  })
}

function buildHourlyFromDashboardInspections(inspections = []) {
  const map = new Map()

  ;(Array.isArray(inspections) ? inspections : []).forEach((insp) => {
    const parsed = parseDashboardDate(getInspectionTimestampRaw(insp))
    if (!parsed) return

    const hour = `${String(parsed.getHours()).padStart(2, '0')}:00`

    if (!map.has(hour)) {
      map.set(hour, {
        hour,
        hora: hour,
        horario_exato: hour,
        aprovado: 0,
        reprovado: 0,
        total: 0,
        eficiencia: 0,
      })
    }

    const row = map.get(hour)
    const result = String(
      insp.teste_capilar ||
      insp.capilar_result ||
      insp.resultado ||
      insp.resultado_final ||
      ''
    ).trim().toUpperCase()

    if (result === 'APROVADO' || result === 'OK') {
      row.aprovado += 1
    } else if (result === 'REPROVADO' || result === 'NG') {
      row.reprovado += 1
    }

    row.total = row.aprovado + row.reprovado
    row.eficiencia = row.total > 0 ? (row.aprovado / row.total) * 100 : 0
  })

  return Array.from(map.values()).sort((a, b) => a.hour.localeCompare(b.hour))
}


function VisionOnlyKpiCards({
  kpis = {},
  loading = false,
  turno = 'AUTO',
  operational = {},
  runtimeLines = [],
}) {
  const okVisao = Number(kpis.visao_aprovado ?? kpis.aprovado ?? 0)
  const ngVisao = Number(kpis.visao_reprovado ?? kpis.reprovado_visao ?? 0)
  const totalTestados = Number(
    operational?.kpis?.total_tested ??
    kpis.visao_total ??
    (okVisao + ngVisao)
  )
  const eficiencia = Number(
    operational?.kpis?.vision_efficiency ??
    kpis.visao_eficiencia ??
    (totalTestados > 0 ? (okVisao / totalTestados) * 100 : 0)
  )
  const linhasAtivas = Number(
    operational?.kpis?.online_lines ??
    kpis.linhas_ativas ??
    0
  )

  const lines = Array.isArray(runtimeLines) ? runtimeLines : []
  const onlineLine = lines.find((line) => line.online) || lines[0] || {}
  const cameraStatus = String(onlineLine.camera_status || 'OFFLINE').toUpperCase()
  const cameraStatusLabel = formatStatusLabel(cameraStatus)
  const cameraFps = Number(onlineLine.camera_fps ?? 0)
  const activeModel =
    operational?.current?.active_model ||
    onlineLine.active_model ||
    '-'

  const cards = [
    {
      title: 'OK VISÃO',
      subtitle: 'Aprovados na inspeção visual',
      value: okVisao,
      tone: 'success',
    },
    {
      title: 'NG VISÃO',
      subtitle: 'Reprovados na inspeção visual',
      value: ngVisao,
      tone: 'danger',
    },
    {
      title: 'TOTAL TESTADOS',
      subtitle: 'Aprovados + reprovados',
      value: totalTestados,
      tone: 'primary',
    },
    {
      title: 'EFICIÊNCIA',
      subtitle: `Turno ${turno || 'AUTO'} | Visão`,
      value: `${eficiencia.toFixed(1)}%`,
      tone: eficiencia >= 90 ? 'success' : eficiencia >= 80 ? 'warning' : 'danger',
    },
    {
      title: 'LINHAS ONLINE',
      subtitle: 'Instâncias respondendo',
      value: linhasAtivas,
      tone: linhasAtivas > 0 ? 'success' : 'danger',
    },
    {
      title: 'CÂMERA',
      subtitle: cameraFps > 0 ? `${cameraFps.toFixed(1)} FPS` : `Modelo ${activeModel}`,
      value: cameraStatusLabel,
      tone: cameraStatus === 'ONLINE' ? 'success' : cameraStatus === 'RECONECTANDO' ? 'warning' : 'danger',
    },
  ]

  return (
    <section className={`vision-kpi-grid ${loading ? 'loading' : ''}`}>
      {cards.map((card) => (
        <article key={card.title} className={`vision-kpi-card ${card.tone}`}>
          <h3>{card.title}</h3>
          <p>{card.subtitle}</p>
          <strong>{card.value}</strong>
          <div className="vision-kpi-progress">
            <span />
          </div>
        </article>
      ))}
    </section>
  )
}

function formatStatusLabel(value, fallback = 'DESLIGADO') {
  const normalized = String(value || fallback).trim().toUpperCase()

  return normalized === 'OFFLINE'
    ? 'DESLIGADO'
    : normalized
}

function formatOperationalDate(value) {
  if (!value) return '-'

  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return String(value)

  return parsed.toLocaleString('pt-BR')
}

function OperationalConsole({
  operational = {},
  runtimeLines = [],
  currentModel = '',
}) {
  const lines = Array.isArray(runtimeLines) ? runtimeLines : []
  const current = operational?.current || {}
  const kpis = operational?.kpis || {}
  const primaryLine = lines.find((line) => line.online) || lines[0] || {}

  const cameraStatus = String(primaryLine.camera_status || 'OFFLINE').toUpperCase()
  const lineStatus = String(primaryLine.status || 'OFFLINE').toUpperCase()
  const cameraStatusLabel = formatStatusLabel(cameraStatus)
  const lineStatusLabel = formatStatusLabel(lineStatus)
  const activeModel =
    current.active_model ||
    primaryLine.active_model ||
    currentModel ||
    '-'

  const lineLabel =
    primaryLine.line_name ||
    primaryLine.instance_id ||
    '-'

  const side = primaryLine.side || '-'
  const cameraFps = Number(primaryLine.camera_fps ?? 0)
  const averageInspection = Number(kpis.average_inspection_ms ?? 0)
  const totalTested = Number(kpis.total_tested ?? 0)
  const visionOk = Number(kpis.vision_ok ?? 0)
  const visionNg = Number(kpis.vision_ng ?? 0)
  const visionEfficiency = Number(
    kpis.vision_efficiency ??
    (totalTested > 0 ? (visionOk / totalTested) * 100 : 0)
  )
  const ngRate = totalTested > 0
    ? (visionNg / totalTested) * 100
    : 0

  let message = 'Aguardando atividade produtiva.'
  let messageTone = 'neutral'

  if (!primaryLine.online) {
    message = 'Linha desligada. Inicie o TuboVision para restabelecer a comunicação com a API.'
    messageTone = 'danger'
  } else if (cameraStatus !== 'ONLINE') {
    message = `Câmera ${cameraStatusLabel.toLowerCase()}. Verifique conexão, captura e iluminação antes de continuar a produção.`
    messageTone = 'warning'
  } else if (totalTested <= 0) {
    message = 'Sistema online e pronto. Aguardando a primeira inspeção do período selecionado.'
    messageTone = 'neutral'
  } else if (visionEfficiency < 80) {
    message = `Eficiência crítica em ${visionEfficiency.toFixed(1)}% (${visionNg} NG de ${totalTested} testes; taxa NG ${ngRate.toFixed(1)}%). Revise as últimas reprovações, o posicionamento da peça, o gabarito e a iluminação.`
    messageTone = 'danger'
  } else if (visionEfficiency < 90) {
    message = `Eficiência abaixo da meta: ${visionEfficiency.toFixed(1)}% (${visionNg} NG de ${totalTested} testes). Acompanhe os motivos técnicos das reprovações antes de liberar a continuidade do lote.`
    messageTone = 'warning'
  } else {
    message = `Operação estável: ${visionEfficiency.toFixed(1)}% de eficiência, ${visionOk} aprovados e ${visionNg} reprovados em ${totalTested} testes.`
    messageTone = 'success'
  }

  return (
    <section className="operational-console">
      <div className="operational-console-header">
        <div>
          <span className="operational-eyebrow">CONSOLE OPERACIONAL</span>
          <h2>Estado atual da inspeção</h2>
        </div>

        <div className={`operational-health ${primaryLine.online ? 'online' : 'offline'}`}>
          <span />
          {primaryLine.online ? 'SISTEMA ONLINE' : 'SISTEMA DESLIGADO'}
        </div>
      </div>

      <div className="operational-console-grid">
        <div className="operational-field">
          <span>Modelo ativo</span>
          <strong>{activeModel}</strong>
        </div>

        <div className="operational-field">
          <span>Linha</span>
          <strong>{lineLabel}</strong>
        </div>

        <div className="operational-field">
          <span>Lado</span>
          <strong>{side}</strong>
        </div>

        <div className="operational-field">
          <span>Status da linha</span>
          <strong>{lineStatusLabel}</strong>
        </div>

        <div className="operational-field">
          <span>Status da câmera</span>
          <strong>{cameraStatusLabel}</strong>
        </div>

        <div className="operational-field">
          <span>FPS da câmera</span>
          <strong>{cameraStatus === 'ONLINE' && cameraFps > 0 ? cameraFps.toFixed(1) : '-'}</strong>
        </div>

        <div className="operational-field">
          <span>Última inspeção</span>
          <strong>{formatOperationalDate(current.last_inspection_at || primaryLine.last_inspection_at)}</strong>
        </div>

        <div className="operational-field">
          <span>Tempo médio</span>
          <strong>{averageInspection > 0 ? `${averageInspection.toFixed(0)} ms` : '-'}</strong>
        </div>
      </div>

      <div className={`operational-message ${messageTone}`}>
        <strong>Orientação:</strong> {message}
      </div>
    </section>
  )
}

export default function DashboardPage({ goSettings }) {
  const [date, setDate] = useState(getLocalISODate())
  const [turno, setTurno] = useState('AUTO')
  const [autoTurno, setAutoTurno] = useState(true)

  const [selectedModel, setSelectedModel] = useState('')
  const [currentInspectionModel, setCurrentInspectionModel] = useState('')
  const [currentVisionState, setCurrentVisionState] = useState({
    linha: '',
    esteira: '',
    instance_id: '',
    lado: '',
    status: 'offline',
    updated_at: '',
  })
  const [modelOptions, setModelOptions] = useState([])
  const [resetAt, setResetAt] = useState(() => readResetAt(getLocalISODate(), 'DIA_TODO', ''))

  const [kpis, setKpis] = useState({
    aprovado: 0,
    reprovado_visao: 0,
    pendente: 0,
    total: 0,
    eficiencia: 0,
    linhas_ativas: 1,
    visao_aprovado: 0,
    visao_reprovado: 0,
    visao_total: 0,
    visao_eficiencia: 0,
    final_aprovado: 0,
    final_total: 0,
    final_eficiencia: 0,
  })

  const [status, setStatus] = useState('SISTEMA INICIALIZANDO...')
  const [statusColor, setStatusColor] = useState(UI.colors.muted)
  const [loading, setLoading] = useState(false)
  const [hourlyData, setHourlyData] = useState([])
  const [filteredCount, setFilteredCount] = useState(0)
  const [operationalData, setOperationalData] = useState({
    kpis: {},
    current: {},
    lines: [],
  })
  const [runtimeLines, setRuntimeLines] = useState([])

  const [activeDashboardTab, setActiveDashboardTab] =
  useState('overview')
  const lastSyncRef = useRef(new Date())
  const refreshSeqRef = useRef(0)
  const wsRef = useRef(null)
  const wsRetryRef = useRef(0)
  const wsRetryTimerRef = useRef(null)
  const wsMountedRef = useRef(false)

  /*
   * A dashboard inicia seguindo o modelo ativo escolhido na tela de inspeção.
   * O usuário ainda pode escolher "Todos" ou outro modelo manualmente para ver histórico.
   * Quando estiver seguindo o ativo, se o app.py trocar de modelo, a dashboard troca também.
   */
  const userSelectedAllModelsRef = useRef(false)
  const followActiveModelRef = useRef(true)
  const lastActiveModelRef = useRef('')

  const turnoFilter = useMemo(
    () => getTurnoFilterValue(autoTurno, turno),
    [autoTurno, turno]
  )

  const turnoStorageKey = useMemo(
    () => getTurnoStorageKey(autoTurno, turno),
    [autoTurno, turno]
  )

  const turnoDisplayLabel = useMemo(
    () => getTurnoDisplayLabel(autoTurno, turno),
    [autoTurno, turno]
  )

  const currentResetKey = useMemo(
    () => buildResetKey(date, turnoStorageKey, selectedModel),
    [date, turnoStorageKey, selectedModel]
  )

  useEffect(() => {
    setResetAt(readResetAt(date, turnoStorageKey, selectedModel))
  }, [date, turnoStorageKey, selectedModel])

  useEffect(() => {
    async function loadModels() {
      try {
        const models = await getModels({ limit: 1000, sinceHours: 240 })
        setModelOptions(sortModels(models))
      } catch (err) {
        console.error('Erro ao carregar modelos:', err)
      }
    }

    loadModels()
  }, [])

  useEffect(() => {
    function storageHandler(e) {
      if (e.key === currentResetKey) {
        setResetAt(readResetAt(date, turnoStorageKey, selectedModel))
      }
    }

    window.addEventListener('storage', storageHandler)

    return () => {
      window.removeEventListener('storage', storageHandler)
    }
  }, [currentResetKey, date, selectedModel, turnoStorageKey])

  const refresh = useCallback(async ({ date: forcedDate, turno: forcedTurno } = {}) => {
    const currentDate = forcedDate ?? date

    // AUTO = produção do dia inteiro.
    // Portanto, não usamos filtro por turno quando autoTurno estiver ativo.
    const forcedIsAuto = String(forcedTurno || '').toUpperCase() === 'AUTO'
    const currentTurno = (autoTurno || forcedIsAuto)
      ? ''
      : String(forcedTurno ?? turnoFilter ?? '').trim()

    const detectedTurno = determineTurno()
    const apiTurno = currentTurno || detectedTurno

    const seq = ++refreshSeqRef.current
    setLoading(true)

    try {
      const [
        summary,
        hourly,
        inspections,
        linhasAtivas,
        systemModel,
        visionState,
        operational,
        runtime,
      ] = await Promise.all([
        getSummary(currentDate, apiTurno),
        getHourly(currentDate, apiTurno),
        getInspectionsConsolidated(500, '', 240),
        getActiveLineCount(),
        getCurrentModelFromSystem(),
        getCurrentVisionState(),
        getOperationalDashboard({
          date: currentDate,
          turno: currentTurno || 'todos',
          model: selectedModel || '',
        }),
        getRuntimeLines(),
      ])

      if (seq !== refreshSeqRef.current) return

      const safeOperational = operational && typeof operational === 'object'
        ? operational
        : { kpis: {}, current: {}, lines: [] }

      const safeRuntimeLines = Array.isArray(runtime)
        ? runtime
        : Array.isArray(safeOperational.lines)
          ? safeOperational.lines
          : []

      setOperationalData(safeOperational)
      setRuntimeLines(safeRuntimeLines)

      const safeVisionState = visionState && typeof visionState === 'object'
        ? visionState
        : {}

      setCurrentVisionState({
        linha: safeVisionState.linha || 'Linha 1',
        esteira: safeVisionState.esteira || 'Esteira 1',
        instance_id: safeVisionState.instance_id || 'linha_1',
        lado: safeVisionState.lado || safeVisionState.side || '',
        status: safeVisionState.status || 'offline',
        updated_at: safeVisionState.updated_at || '',
      })

      const stateModel = safeVisionState.modelo_ativo || safeVisionState.active_model || safeVisionState.model || ''

      const latestInspectionModel = getLatestInspectionModel(inspections, currentDate, currentTurno)

      /*
       * Modelo atual real:
       * 1. Primeiro tenta pegar o modelo ativo publicado pelo sistema/run_app.py.
       * 2. Se não vier, usa o modelo da última inspeção registrada.
       */
      const latestModel = stateModel || systemModel || latestInspectionModel || ''

      if (latestModel) {
        setCurrentInspectionModel(latestModel)
        setModelOptions((prev) => sortModels([...(Array.isArray(prev) ? prev : []), latestModel]))
      } else {
        setCurrentInspectionModel('')
      }

      /*
       * Regra de filtro:
       * - Por padrão, acompanha o modelo ativo da inspeção.
       * - Se o usuário escolher "Todos", mostra todos.
       * - Se o usuário escolher outro modelo manualmente, mantém o histórico desse modelo.
       * - Se o modelo ativo trocar e a dashboard estiver em modo automático, troca junto.
       */
      const activeModelChanged = latestModel && latestModel !== lastActiveModelRef.current

      if (latestModel) {
        lastActiveModelRef.current = latestModel
      }

      const shouldFollowActiveModel =
        Boolean(latestModel) &&
        followActiveModelRef.current &&
        !userSelectedAllModelsRef.current

      const effectiveModel = shouldFollowActiveModel
        ? latestModel
        : (selectedModel || '')

      if (shouldFollowActiveModel && selectedModel !== latestModel) {
        setSelectedModel(latestModel)
      }

      if (activeModelChanged && followActiveModelRef.current && !userSelectedAllModelsRef.current) {
        setStatus(`MODELO ATIVO ALTERADO: ${latestModel}`)
        setStatusColor(UI.colors.primary)
      }

      const currentResetAt = readResetAt(currentDate, currentTurno || 'DIA_TODO', effectiveModel)
      setResetAt(currentResetAt)

      /*
       * A tabela já mostrou a inspeção, então os cards e o gráfico precisam
       * ser calculados pela mesma fonte: lista de inspeções.
       *
       * Não usamos mais o resumo/hora da API quando há inspeções, porque alguns
       * registros chegam com data no formato brasileiro (19/5/2026, 13:42:08).
       * O filtro local abaixo entende esse formato e mantém tabela, cards e gráfico sincronizados.
       */
      const filtered = filterDashboardInspectionsLocal(inspections, {
        date: currentDate,
        turno: currentTurno,
        model: effectiveModel,
        resetAfter: currentResetAt,
      })

      /*
       * Os cards usam o resumo oficial da API.
       * A lista de inspe??es ? mantida somente para a tabela e filtros locais.
       */
      const normalizedKpis = buildKpisFromHourly(summary, hourly)
      const operationalKpis = safeOperational.kpis || {}

      normalizedKpis.visao_aprovado = Number(
        operationalKpis.vision_ok ?? normalizedKpis.visao_aprovado ?? 0
      )
      normalizedKpis.aprovado = normalizedKpis.visao_aprovado
      normalizedKpis.visao_reprovado = Number(
        operationalKpis.vision_ng ?? normalizedKpis.visao_reprovado ?? 0
      )
      normalizedKpis.reprovado_visao = normalizedKpis.visao_reprovado
      normalizedKpis.visao_total = Number(
        operationalKpis.total_tested ?? normalizedKpis.visao_total ?? 0
      )
      normalizedKpis.total = normalizedKpis.visao_total
      normalizedKpis.visao_eficiencia = Number(
        operationalKpis.vision_efficiency ?? normalizedKpis.visao_eficiencia ?? 0
      )
      normalizedKpis.eficiencia = normalizedKpis.visao_eficiencia
      normalizedKpis.linhas_ativas = Number(
        operationalKpis.online_lines ??
        linhasAtivas ??
        summary.linhas_ativas ??
        0
      )

      /*
       * O gr?fico usa primeiro o endpoint hor?rio da API.
       * S? utiliza as inspe??es locais como fallback.
       */
      const hourlyFromApi = Array.isArray(hourly) ? hourly : []
      const hourlyFromFiltered = buildHourlyFromDashboardInspections(filtered)

      setKpis(normalizedKpis)
      setHourlyData(
        hourlyFromApi.length > 0
          ? hourlyFromApi
          : hourlyFromFiltered
      )
      setFilteredCount(filtered.length)

      lastSyncRef.current = new Date()
      setStatusColor(UI.colors.muted)
      setStatus(
        `ÚLTIMA ATUALIZAÇÃO: ${lastSyncRef.current.toLocaleTimeString()} | DATA: ${currentDate} | TURNO: ${currentTurno || 'Dia todo'} | TURNO ATUAL: T${detectedTurno}` +
        (latestModel ? ` | MODELO ATUAL: ${latestModel}` : '') +
        (
          safeVisionState.linha || safeVisionState.esteira
            ? (
                String(safeVisionState.status || '').trim().toLowerCase() === 'online'
                  ? ` | RODANDO EM: ${safeVisionState.linha || '-'} - ${safeVisionState.esteira || '-'}${safeVisionState.lado ? ` - Lado ${safeVisionState.lado}` : ''}`
                  : ` | SISTEMA DESLIGADO | ÚLTIMA LINHA: ${safeVisionState.linha || '-'} - ${safeVisionState.esteira || '-'}${safeVisionState.lado ? ` - Lado ${safeVisionState.lado}` : ''}`
              )
            : ''
        )
      )
    } catch (err) {
      if (seq !== refreshSeqRef.current) return

      console.error('Falha na sincronização:', err)
      setStatus('ERRO DE COMUNICAÇÃO COM API')
      setStatusColor(UI.colors.danger)
    } finally {
      if (seq === refreshSeqRef.current) {
        setLoading(false)
      }
    }
  }, [autoTurno, date, selectedModel, turnoFilter])

  const connectGlobalWs = useCallback((currentDate) => {
    if (!wsMountedRef.current) return

    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const host = window.location.hostname || 'localhost'

    try {
      const ws = new WebSocket(`${protocol}://${host}:8002/ws/global`)
      wsRef.current = ws

      ws.onopen = () => {
        wsRetryRef.current = 0
        setStatus('SISTEMA ONLINE (WS GLOBAL API 8000)')
        setStatusColor(UI.colors.success)
      }

      ws.onmessage = (e) => {
        try {
          const data = JSON.parse(e.data)
          const eventosValidos = [
            'inspection_consolidated',
            'inspection_updated',
            'inspection_completed',
            'new_inspection',
            'model_changed',
            'active_model_changed',
          ]

          if (eventosValidos.includes(data.type)) {
            refresh({ date: currentDate })
            getModels({ limit: 1000, sinceHours: 240 }).then((models) => {
              setModelOptions(sortModels(models))
            }).catch(() => {})

            setStatus(`NOVA ATUALIZAÇÃO: ${new Date().toLocaleTimeString()}`)
            setStatusColor(UI.colors.primary)
          }
        } catch (err) {
          console.error('Erro ao processar mensagem WS:', err)
        }
      }

      ws.onerror = () => {
        setStatus('CONEXÃO EM MODO HÍBRIDO (POLLING ATIVO)')
        setStatusColor(UI.colors.warning)
      }

      ws.onclose = () => {
        if (!wsMountedRef.current) return

        const delay = Math.min(2000 * Math.pow(2, wsRetryRef.current), 30000)
        wsRetryRef.current += 1
        wsRetryTimerRef.current = setTimeout(() => connectGlobalWs(currentDate), delay)
      }
    } catch (e) {
      console.error('Falha ao iniciar WebSocket:', e)
    }
  }, [refresh])

  useEffect(() => {
    wsMountedRef.current = true
    wsRetryRef.current = 0

    connectGlobalWs(date)
    refresh({ date })

    // WebSocket é o caminho principal (tempo real). O polling de 2 s é apenas
    // fallback local caso o WS esteja temporariamente indisponível.
    const pollInterval = setInterval(() => {
      refresh({ date })
    }, 2000)

    return () => {
      wsMountedRef.current = false
      clearInterval(pollInterval)
      clearTimeout(wsRetryTimerRef.current)

      if (wsRef.current) {
        wsRef.current.onclose = null
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [date, turno, selectedModel, resetAt, connectGlobalWs, refresh])

  function handleTurnoChange(nextTurno) {
    if (nextTurno === 'AUTO') {
      setAutoTurno(true)
      setTurno('AUTO')
      refresh({ date, turno: '' })

      return
    }

    setAutoTurno(false)
    setTurno(nextTurno)
    refresh({ date, turno: nextTurno })
  }

  function handleModelChange(nextModel) {
    const model = nextModel || ''

    /*
     * Se escolher "Todos", mostra todos os modelos.
     * Se escolher o modelo ativo atual, volta a acompanhar automaticamente a inspeção.
     * Se escolher outro modelo, entra em modo histórico/manual para consultar resultados antigos.
     */
    userSelectedAllModelsRef.current = model === ''
    followActiveModelRef.current = Boolean(model && currentInspectionModel && model === currentInspectionModel)

    setSelectedModel(model)

    const currentReset = readResetAt(date, turnoStorageKey, model)
    setResetAt(currentReset)

    refresh({ date, turno: turnoFilter })
  }

  function handleResetDay() {
    const key = buildResetKey(date, turnoStorageKey, selectedModel)

    if (resetAt) {
      const confirmClear = window.confirm(
        'O reset visual já está ativo para essa data/turno/modelo. Deseja limpar o reset e voltar a mostrar tudo?'
      )

      if (!confirmClear) return

      localStorage.removeItem(key)
      setResetAt('')
      refresh({ date, turno: turnoFilter })

      return
    }

    const labelModel = selectedModel ? `modelo ${selectedModel}` : 'todos os modelos'
    const confirmed = window.confirm(
      `Resetar visualmente a produção de hoje para ${labelModel}?\n\n` +
      'Isso não apaga o banco de dados. O dashboard passa a contar somente as inspeções novas a partir de agora.'
    )

    if (!confirmed) return

    const nowIso = new Date().toISOString()

    localStorage.setItem(key, nowIso)
    setResetAt(nowIso)
    refresh({ date, turno: turnoFilter })
  }

    const resetLabel = resetAt
    ? new Date(resetAt).toLocaleTimeString(
        'pt-BR',
        {
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        }
      )
    : ''

  const activeFilterLabel = selectedModel
    ? followActiveModelRef.current &&
      currentInspectionModel === selectedModel
      ? `Modelo ${selectedModel} (ativo)`
      : `Modelo ${selectedModel}`
    : (
        currentInspectionModel &&
        !userSelectedAllModelsRef.current
      )
        ? `Modelo atual ${currentInspectionModel}`
        : 'Todos os modelos'

  const runningLocation = [
    currentVisionState.linha,
    currentVisionState.esteira,
  ]
    .filter(Boolean)
    .join(' - ')

  const safeRuntimeLines = Array.isArray(runtimeLines)
    ? runtimeLines
    : []

  const primaryRuntimeLine =
    safeRuntimeLines.find(
      (line) => Boolean(line?.online)
    ) ||
    safeRuntimeLines[0] ||
    {}

  const statusLineLabel =
    primaryRuntimeLine.line_name ||
    primaryRuntimeLine.instance_id ||
    currentVisionState.linha ||
    currentVisionState.esteira ||
    ''

  const statusCamera =
    primaryRuntimeLine.camera_status ||
    (
      primaryRuntimeLine.online
        ? 'ONLINE'
        : 'OFFLINE'
    )

  const statusCameraLabel = formatStatusLabel(statusCamera)

  const statusActiveModel =
    operationalData?.current?.active_model ||
    primaryRuntimeLine.active_model ||
    currentInspectionModel ||
    selectedModel ||
    ''

  const totalTestados = Number(
    kpis.visao_total ??
    kpis.total ??
    (
      Number(
        kpis.visao_aprovado ??
        kpis.aprovado ??
        0
      ) +
      Number(
        kpis.visao_reprovado ??
        kpis.reprovado_visao ??
        0
      )
    )
  )

  const eficienciaVisao = Number(
    kpis.visao_eficiencia ??
    kpis.eficiencia ??
    0
  )

  return (
    <div className="dashboard-app-container">
      <Topbar
        date={date}
        setDate={setDate}
        turno={turno}
        setTurno={handleTurnoChange}
        onRefresh={() => (
          refresh({
            date,
            turno: turnoFilter,
          })
        )}
        autoTurno={autoTurno}
        modelOptions={modelOptions}
        selectedModel={selectedModel}
        setSelectedModel={handleModelChange}
        onResetDay={handleResetDay}
        resetActive={Boolean(resetAt)}
      />

      <main className="container dashboard-main-content">
        <nav
          className="dashboard-tabs"
          aria-label="Navegação da dashboard"
        >
          <button
            type="button"
            className={
              activeDashboardTab === 'overview'
                ? 'dashboard-tab active'
                : 'dashboard-tab'
            }
            aria-current={
              activeDashboardTab === 'overview'
                ? 'page'
                : undefined
            }
            onClick={() => {
              setActiveDashboardTab('overview')
            }}
          >
            <span className="dashboard-tab-icon">
              ◫
            </span>

            <span>
              Visão geral
            </span>
          </button>

          <button
            type="button"
            className={
              activeDashboardTab === 'inspections'
                ? 'dashboard-tab active'
                : 'dashboard-tab'
            }
            aria-current={
              activeDashboardTab === 'inspections'
                ? 'page'
                : undefined
            }
            onClick={() => {
              setActiveDashboardTab('inspections')
            }}
          >
            <span className="dashboard-tab-icon">
              ≡
            </span>

            <span>
              Resultados das inspeções
            </span>

            <span className="dashboard-tab-counter">
              {Number(filteredCount || 0)}
            </span>
          </button>

          <button
            type="button"
            className={activeDashboardTab === 'machine-time' ? 'dashboard-tab active' : 'dashboard-tab'}
            aria-current={activeDashboardTab === 'machine-time' ? 'page' : undefined}
            onClick={() => setActiveDashboardTab('machine-time')}
          >
            <span className="dashboard-tab-icon">◷</span>
            <span>Controle de tempo da máquina</span>
          </button>
        </nav>

        {activeDashboardTab === 'overview' && (
          <div className="dashboard-tab-content">
            <VisionOnlyKpiCards
              kpis={kpis}
              loading={loading}
              turno={turnoDisplayLabel}
              operational={operationalData}
              runtimeLines={runtimeLines}
            />

            <OperationalConsole
              operational={operationalData}
              runtimeLines={runtimeLines}
              currentModel={currentInspectionModel}
            />

            <section
              className={`main-panel dashboard-chart-panel ${
                loading ? 'loading' : ''
              }`}
              aria-label="Produtividade horária consolidada"
            >
              <div className="panel-header dashboard-panel-header">
                <div className="panel-title">
                  <h2>
                    Produtividade Horária Consolidada
                  </h2>

                  <span
                    className="live-indicator pulse"
                    aria-label="Atualização em tempo real ativa"
                  >
                    MODO REAL-TIME
                  </span>
                </div>
              </div>

              <div className="dashboard-filter-summary">
                <div className="dashboard-summary-row">
                  <span className="dashboard-summary-item">
                    <strong>Data:</strong>
                    <span>{date}</span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Turno:</strong>
                    <span>{turnoDisplayLabel}</span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Modelo atual:</strong>
                    <span>
                      {currentInspectionModel || '-'}
                    </span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Rodando em:</strong>
                    <span>
                      {runningLocation || '-'}
                    </span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Filtro:</strong>
                    <span>{activeFilterLabel}</span>
                  </span>
                </div>

                <div className="dashboard-summary-row">
                  <span className="dashboard-summary-item">
                    <strong>OK visão:</strong>

                    <span>
                      {Number(
                        kpis.visao_aprovado ??
                        kpis.aprovado ??
                        0
                      ).toLocaleString('pt-BR')}
                    </span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>NG visão:</strong>

                    <span>
                      {Number(
                        kpis.visao_reprovado ??
                        kpis.reprovado_visao ??
                        0
                      ).toLocaleString('pt-BR')}
                    </span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Total testados:</strong>

                    <span>
                      {totalTestados.toLocaleString(
                        'pt-BR'
                      )}
                    </span>
                  </span>
                </div>

                <div className="dashboard-summary-row">
                  <span className="dashboard-summary-item">
                    <strong>Eficiência visão:</strong>

                    <span>
                      {eficienciaVisao.toFixed(2)}%
                    </span>
                  </span>

                  <span className="dashboard-summary-item">
                    <strong>Linhas ativas:</strong>

                    <span>
                      {Number(
                        kpis.linhas_ativas ?? 0
                      ).toLocaleString('pt-BR')}
                    </span>
                  </span>

                  {(selectedModel || resetAt) && (
                    <span className="dashboard-summary-item">
                      <strong>
                        Inspeções filtradas:
                      </strong>

                      <span>
                        {Number(
                          filteredCount || 0
                        ).toLocaleString('pt-BR')}
                      </span>
                    </span>
                  )}

                  {currentVisionState.status && (
                    <span className="dashboard-summary-item">
                      <strong>Status visão:</strong>

                      <span>
                        {formatStatusLabel(
                          currentVisionState.status
                        )}
                      </span>
                    </span>
                  )}
                </div>

                {resetAt && (
                  <div
                    className="reset-alert"
                    role="status"
                  >
                    <strong>
                      Reset visual ativo desde {resetLabel}.
                    </strong>

                    <span>
                      O histórico não foi apagado. A tela
                      está contabilizando somente os testes
                      recebidos após o reset.
                    </span>
                  </div>
                )}
              </div>

              <div className="chart-wrap">
                <HourlyChart data={hourlyData} />
              </div>

              <StatusBar
                status={status}
                statusColor={statusColor}
                lineStatus={statusLineLabel}
                cameraStatus={statusCameraLabel}
                activeModel={statusActiveModel}
              />
            </section>
          </div>
        )}

        {activeDashboardTab === 'machine-time' && (
          <MachineTimeControl
            date={date}
            turno={turnoFilter}
          />
        )}

        {activeDashboardTab === 'inspections' && (
          <section className="dashboard-results-page dashboard-results-page--full-failure-reason">
            <header className="dashboard-results-header">
              <div>
                <span className="dashboard-results-eyebrow">
                  RESULTADOS
                </span>

                <h2>
                  Inspeções visuais
                </h2>

                <p>
                  Consulte os resultados, horários, confiança,
                  motivo completo da reprovação e evidências das inspeções.
                </p>
              </div>

              <button
                type="button"
                className="dashboard-results-back"
                onClick={() => {
                  setActiveDashboardTab('overview')
                }}
              >
                ← Voltar para visão geral
              </button>
            </header>

            <div className="dashboard-results-filters">
              <span>
                <strong>Data:</strong> {date}
              </span>

              <span>
                <strong>Turno:</strong>{' '}
                {turnoDisplayLabel}
              </span>

              <span>
                <strong>Modelo:</strong>{' '}
                {selectedModel || 'Todos'}
              </span>

              <span>
                <strong>Total:</strong>{' '}
                {Number(
                  filteredCount || 0
                ).toLocaleString('pt-BR')}
              </span>
            </div>

            <div className="data-table-container">
              <InspectionsTable
                selectedModel={selectedModel}
                date={date}
                turno={turnoFilter}
                resetAt={resetAt}
              />
            </div>
          </section>
        )}
      </main>
    </div>
  )
}
