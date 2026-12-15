import EvidencePreview, { EvidenceThumbnail } from './EvidencePreview'
import {getInspectionPage} from '../api'
import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  buildEvidenceFolderUrl,
  buildEvidenceImageUrl,
  extractInspectionModel,
  filterInspections,
  getConfiguredInstances,
  getInspectionsConsolidated,
} from '../api'

const MAX_VISIBLE_INSPECTIONS = 50
const POLLING_INTERVAL_MS = 2000
const MAX_WS_RETRY_DELAY_MS = 30000

function normalizeStatus(value, fallback = 'PENDENTE') {
  const normalized = String(value || fallback)
    .trim()
    .toUpperCase()

  if (normalized === 'OK') {
    return 'APROVADO'
  }

  if (normalized === 'NG') {
    return 'REPROVADO'
  }

  if (
    normalized === 'APROVADO' ||
    normalized === 'REPROVADO' ||
    normalized === 'PENDENTE'
  ) {
    return normalized
  }

  return fallback
}

function getBadgeClass(result) {
  const normalized = normalizeStatus(result)

  if (normalized === 'APROVADO') {
    return 'badge-success'
  }

  if (normalized === 'REPROVADO') {
    return 'badge-danger'
  }

  if (normalized === 'PENDENTE') {
    return 'badge-warning'
  }

  return 'badge-secondary'
}

function formatDateTime(timestamp) {
  if (!timestamp) {
    return '-'
  }

  const parsed = new Date(timestamp)

  if (Number.isNaN(parsed.getTime())) {
    return String(timestamp)
  }

  return parsed.toLocaleString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function formatDuration(value) {
  const duration = Number(value)

  if (!Number.isFinite(duration) || duration <= 0) {
    return '-'
  }

  if (duration < 1000) {
    return `${duration.toFixed(0)} ms`
  }

  return `${(duration / 1000).toFixed(2)} s`
}

function formatConfidence(value) {
  const confidence = Number(value)

  if (!Number.isFinite(confidence) || confidence < 0) {
    return '-'
  }

  const percentage =
    confidence <= 1
      ? confidence * 100
      : confidence

  return `${Math.min(100, percentage).toFixed(1)}%`
}

function getLineLabel(insp = {}, instanceNameMap = {}) {
  return (
    insp.line_name ||
    instanceNameMap[insp.instance_id] ||
    insp.instance_id ||
    '-'
  )
}

function getSideLabel(insp = {}) {
  return (
    insp.side ||
    insp.line_side ||
    insp.lado ||
    '-'
  )
}

function getDisplayItemId(insp = {}) {
  const rawItemId = String(insp.item_id || '').trim()
  const side = String(getSideLabel(insp) || '')
    .trim()
    .toUpperCase()

  if (!rawItemId) {
    return '-'
  }

  if (!side || side === '-') {
    return rawItemId
  }

  const escapedSide = side.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const sidePattern = new RegExp(`(^|_)${escapedSide}(_|$)`, 'i')

  if (sidePattern.test(rawItemId)) {
    return rawItemId
  }

  const parts = rawItemId.split('_')

  if (parts.length >= 2) {
    const lastPart = parts.pop()
    return `${parts.join('_')}_${side}_${lastPart}`
  }

  return `${rawItemId}_${side}`
}

function parseReasonsList(insp = {}) {
  const raw =
    insp.motivos_json ??
    insp.motivos ??
    insp.reasons ??
    []

  if (Array.isArray(raw)) {
    return raw.filter(Boolean).map(String)
  }

  if (typeof raw === 'string') {
    try {
      const parsed = JSON.parse(raw)
      return Array.isArray(parsed)
        ? parsed.filter(Boolean).map(String)
        : [String(parsed)]
    } catch {
      return raw.trim() ? [raw.trim()] : []
    }
  }

  return []
}

function isGenericFailureReason(reason = '') {
  const normalized = String(reason)
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')

  return (
    !normalized ||
    normalized.includes('reprovado por divergencia contra o gabarito') ||
    normalized === 'decisao: reprovado' ||
    normalized === 'reprovado'
  )
}

function formatPercentRatio(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return null
  const percentage = Math.abs(number) <= 1 ? number * 100 : number
  return `${percentage.toFixed(1)}%`
}

function translateTechnicalReason(reason = '') {
  const text = String(reason || '').trim()
  if (!text) return ''

  if (text.startsWith('medidas_fisicas_fora_do_gabarito:')) {
    const payload = text.split(':').slice(1).join(':')
    const labels = {
      area_fora_do_gabarito: 'Área fora do gabarito',
      perimetro_fora_do_gabarito: 'Perímetro fora do gabarito',
      comprimento_rotacionado_fora: 'Comprimento rotacionado fora do gabarito',
      largura_rotacionada_fora: 'Largura rotacionada fora do gabarito',
      forma_fora_do_gabarito: 'Formato fora do gabarito',
    }

    const details = payload
      .split('|')
      .map((part) => {
        const separatorIndex = part.lastIndexOf(':')
        if (separatorIndex < 0) return null
        const key = part.slice(0, separatorIndex)
        const value = part.slice(separatorIndex + 1)
        const label = labels[key] || humanizeTechnicalKey(key)
        const formatted = formatPercentRatio(value)
        return formatted ? `${label}: ${formatted}` : null
      })
      .filter(Boolean)

    return details.length
      ? `Medidas físicas fora do gabarito — ${details.join(' | ')}`
      : 'Medidas físicas fora do gabarito'
  }

  if (text.startsWith('ng_fisico_confirmado:')) {
    const payload = text.split(':').slice(1).join(':')
    const matches = [...payload.matchAll(/(forma|area|dim|conf)(-?\d+(?:\.\d+)?)/g)]
    const labels = {
      forma: 'Forma',
      area: 'Área',
      dim: 'Similaridade dimensional',
      conf: 'Confiança técnica',
    }
    const details = matches.map((match) => (
      `${labels[match[1]]}: ${formatPercentRatio(match[2])}`
    ))
    return details.length
      ? `NG físico confirmado — ${details.join(' | ')}`
      : 'NG físico confirmado'
  }

  if (text.startsWith('ponta_cortada_pequena_confirmada:')) {
    return 'Ponta menor que o gabarito confirmada'
  }

  if (text.startsWith('ponta_cortada_forte:')) {
    return 'Ponta significativamente menor que o gabarito'
  }

  if (text.startsWith('trecho_curto_ou_fora_do_gabarito')) {
    return 'Trecho curto ou fora do gabarito'
  }

  if (text.startsWith('captura_inconclusiva_segmentacao:')) {
    return 'Captura inconclusiva por segmentação — repetir inspeção'
  }

  if (text.startsWith('range_modelo_') && text.includes('MANTEM_NG_FISICO')) {
    return 'Faixa de confiança manteve o NG físico identificado'
  }

  return text
}

function getTechnicalFailureReasons(insp = {}) {
  const priorityPrefixes = [
    'medidas_fisicas_fora_do_gabarito:',
    'ponta_cortada_pequena_confirmada:',
    'ponta_cortada_forte:',
    'trecho_curto_ou_fora_do_gabarito',
    'captura_inconclusiva_segmentacao:',
    'ng_fisico_confirmado:',
    'range_modelo_',
  ]

  return parseReasonsList(insp)
    .filter((reason) => priorityPrefixes.some((prefix) => String(reason).startsWith(prefix)))
    .map(translateTechnicalReason)
    .filter(Boolean)
}

function buildTechnicalSummary(insp = {}) {
  const reasons = parseReasonsList(insp)
  const nonConformities = []
  const measurements = []
  const diagnosis = []

  const addUnique = (target, label, value = '') => {
    const normalizedLabel = String(label || '').trim()
    const normalizedValue = String(value || '').trim()

    if (!normalizedLabel) return

    const identity = `${normalizedLabel}|${normalizedValue}`
    if (target.some((item) => item.identity === identity)) return

    target.push({
      identity,
      label: normalizedLabel,
      value: normalizedValue,
    })
  }

  reasons.forEach((reason) => {
    const text = String(reason || '').trim()

    if (text.startsWith('medidas_fisicas_fora_do_gabarito:')) {
      const payload = text.split(':').slice(1).join(':')
      const labels = {
        area_fora_do_gabarito: 'Área fora do gabarito',
        perimetro_fora_do_gabarito: 'Perímetro fora do gabarito',
        comprimento_rotacionado_fora: 'Comprimento rotacionado fora do gabarito',
        largura_rotacionada_fora: 'Largura rotacionada fora do gabarito',
        forma_fora_do_gabarito: 'Formato fora do gabarito',
      }

      payload.split('|').forEach((part) => {
        const separatorIndex = part.lastIndexOf(':')
        if (separatorIndex < 0) return

        const key = part.slice(0, separatorIndex)
        const value = part.slice(separatorIndex + 1)
        const formatted = formatPercentRatio(value)

        addUnique(
          nonConformities,
          labels[key] || humanizeTechnicalKey(key),
          formatted || value
        )
      })
      return
    }

    if (text.startsWith('ng_fisico_confirmado:')) {
      const payload = text.split(':').slice(1).join(':')
      const labels = {
        forma: 'Forma',
        area: 'Área',
        dim: 'Similaridade dimensional',
        conf: 'Confiança técnica',
      }

      ;[...payload.matchAll(/(forma|area|dim|conf)(-?\d+(?:\.\d+)?)/g)]
        .forEach((match) => {
          addUnique(
            measurements,
            labels[match[1]],
            formatPercentRatio(match[2]) || match[2]
          )
        })

      addUnique(diagnosis, 'NG físico confirmado')
      return
    }

    if (text.startsWith('range_modelo_') && text.includes('MANTEM_NG_FISICO')) {
      addUnique(
        diagnosis,
        'Faixa de confiança manteve a reprovação física'
      )
      return
    }

    if (text.startsWith('ponta_cortada_pequena_confirmada:')) {
      addUnique(nonConformities, 'Ponta menor que o gabarito')
      return
    }

    if (text.startsWith('ponta_cortada_forte:')) {
      addUnique(nonConformities, 'Ponta significativamente menor que o gabarito')
      return
    }

    if (text.startsWith('trecho_curto_ou_fora_do_gabarito')) {
      addUnique(nonConformities, 'Trecho curto ou fora do gabarito')
      return
    }

    if (text.startsWith('captura_inconclusiva_segmentacao:')) {
      addUnique(diagnosis, 'Captura inconclusiva — repetir inspeção')
    }
  })

  const sections = [
    {
      key: 'non-conformities',
      title: 'Não conformidades identificadas',
      tone: 'danger',
      items: nonConformities,
    },
    {
      key: 'measurements',
      title: 'Medições da inspeção',
      tone: 'neutral',
      items: measurements,
    },
    {
      key: 'diagnosis',
      title: 'Diagnóstico da decisão',
      tone: 'warning',
      items: diagnosis,
    },
  ]

  return sections.filter((section) => section.items.length > 0)
}

function getFailureReason(insp = {}) {
  const technicalReasons = getTechnicalFailureReasons(insp)
  if (technicalReasons.length > 0) {
    return technicalReasons.join(' | ')
  }

  const direct =
    insp.failure_reason ||
    insp.motivo_principal ||
    insp.reason ||
    ''

  if (direct && !isGenericFailureReason(direct)) {
    return String(direct)
  }

  const reasons = parseReasonsList(insp)
    .filter((reason) => !isGenericFailureReason(reason))

  if (reasons.length > 0) {
    return reasons.map(translateTechnicalReason).join(' | ')
  }

  return direct ? String(direct) : ''
}


function parseJsonValue(value) {
  if (value === undefined || value === null || value === '') {
    return null
  }

  if (typeof value !== 'string') {
    return value
  }

  const text = value.trim()

  if (!text) {
    return null
  }

  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

function humanizeTechnicalKey(key) {
  const normalized = String(key || '')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .trim()

  if (!normalized) {
    return 'Informação'
  }

  const labels = {
    area: 'Área',
    area_atual: 'Área atual',
    current_area: 'Área atual',
    template_area: 'Área do gabarito',
    reference_area: 'Área do gabarito',
    area_diff: 'Diferença de área',
    area_difference: 'Diferença de área',
    perimetro: 'Perímetro',
    perimeter: 'Perímetro',
    current_perimeter: 'Perímetro atual',
    template_perimeter: 'Perímetro do gabarito',
    perimeter_diff: 'Diferença de perímetro',
    perimeter_difference: 'Diferença de perímetro',
    comprimento: 'Comprimento',
    length: 'Comprimento',
    current_length: 'Comprimento atual',
    rotated_length: 'Comprimento rotacionado atual',
    template_length: 'Comprimento do gabarito',
    reference_length: 'Comprimento do gabarito',
    length_diff: 'Diferença de comprimento',
    largura: 'Largura',
    width: 'Largura',
    current_width: 'Largura atual',
    rotated_width: 'Largura rotacionada atual',
    template_width: 'Largura do gabarito',
    reference_width: 'Largura do gabarito',
    width_diff: 'Diferença de largura',
    area_fora_do_gabarito: 'Diferença de área',
    perimetro_fora_do_gabarito: 'Diferença de perímetro',
    comprimento_rotacionado_fora: 'Diferença de comprimento rotacionado',
    largura_rotacionada_fora: 'Diferença de largura rotacionada',
    dimensional_similarity: 'Similaridade dimensional',
    technical_confidence: 'Confiança técnica',
    shape_similarity: 'Similaridade de forma',
    area_similarity: 'Similaridade de área',
    hu_similarity: 'Compatibilidade Hu',
    confidence: 'Confiança',
    failure_category: 'Categoria da falha',
    failure_reason: 'Motivo técnico',
    reasons: 'Motivos',
    motivos: 'Motivos',
  }

  const direct = labels[String(key || '').toLowerCase()]

  if (direct) {
    return direct
  }

  return normalized.charAt(0).toUpperCase() + normalized.slice(1)
}

function formatTechnicalValue(value, key = '') {
  if (value === undefined || value === null || value === '') {
    return '-'
  }

  if (typeof value === 'boolean') {
    return value ? 'Sim' : 'Não'
  }

  if (Array.isArray(value)) {
    return value
      .filter((item) => item !== undefined && item !== null && item !== '')
      .map((item) => formatTechnicalValue(item, key))
      .join(' | ')
  }

  if (typeof value === 'object') {
    return JSON.stringify(value)
  }

  const number = Number(value)
  const normalizedKey = String(key || '').toLowerCase()

  if (Number.isFinite(number) && String(value).trim() !== '') {
    if (
      normalizedKey.includes('percent') ||
      normalizedKey.includes('similarity') ||
      normalizedKey.includes('confidence') ||
      normalizedKey.endsWith('_diff') ||
      normalizedKey.includes('difference')
    ) {
      const percentage = Math.abs(number) <= 1 ? number * 100 : number
      return `${percentage.toFixed(1)}%`
    }

    if (
      normalizedKey.includes('area') ||
      normalizedKey.includes('perimeter') ||
      normalizedKey.includes('perimetro') ||
      normalizedKey.includes('length') ||
      normalizedKey.includes('width') ||
      normalizedKey.includes('comprimento') ||
      normalizedKey.includes('largura') ||
      normalizedKey.includes('fio')
    ) {
      return `${number.toFixed(number % 1 === 0 ? 0 : 1)} px`
    }

    return number.toLocaleString('pt-BR', {
      maximumFractionDigits: 2,
    })
  }

  return String(value)
}

function collectTechnicalDetails(insp = {}) {
  const details = []
  const seen = new Set()
  const ignoredKeys = new Set([
    'id',
    'item_id',
    'track_id',
    'timestamp_fim',
    'timestamp_inicio',
    'created_at',
    'resultado',
    'capilar_result',
    'flow_result',
    'instance_id',
    'model_name',
    'modelo',
    'line_name',
    'line_number',
    'side',
    'turno',
    'evidence_path',
    'image_data',
    'source_mode',
    'operator_id',
    'operator_name',
    'machine_ip',
  ])

  function addDetail(key, value, source = '') {
    if (ignoredKeys.has(String(key || '').toLowerCase())) {
      return
    }

    if (
      value === undefined ||
      value === null ||
      value === '' ||
      typeof value === 'function'
    ) {
      return
    }

    if (typeof value === 'object' && !Array.isArray(value)) {
      Object.entries(value).forEach(([childKey, childValue]) => {
        addDetail(childKey, childValue, key)
      })
      return
    }

    const formattedValue = formatTechnicalValue(value, key)

    if (!formattedValue || formattedValue === '-') {
      return
    }

    const identity = `${String(key).toLowerCase()}|${formattedValue}`

    if (seen.has(identity)) {
      return
    }

    seen.add(identity)
    details.push({
      key: `${source || 'root'}-${key}-${details.length}`,
      label: humanizeTechnicalKey(key),
      value: formattedValue,
    })
  }

  const parsedMotivos = parseJsonValue(
    insp.motivos_json ?? insp.motivos ?? insp.reasons
  )

  if (parsedMotivos && typeof parsedMotivos === 'object') {
    if (Array.isArray(parsedMotivos)) {
      parsedMotivos
        .filter(Boolean)
        .forEach((reason, index) => {
          const text = String(reason)

          if (text.startsWith('medidas_fisicas_fora_do_gabarito:')) {
            const payload = text.split(':').slice(1).join(':')
            payload.split('|').forEach((part) => {
              const separatorIndex = part.lastIndexOf(':')
              if (separatorIndex < 0) return
              const key = part.slice(0, separatorIndex)
              const value = part.slice(separatorIndex + 1)
              addDetail(key, value, 'medidas_fisicas')
            })
            return
          }

          if (text.startsWith('ng_fisico_confirmado:')) {
            const payload = text.split(':').slice(1).join(':')
            ;[...payload.matchAll(/(forma|area|dim|conf)(-?\d+(?:\.\d+)?)/g)]
              .forEach((match) => {
                const keyMap = {
                  forma: 'shape_similarity',
                  area: 'area_similarity',
                  dim: 'dimensional_similarity',
                  conf: 'technical_confidence',
                }
                addDetail(keyMap[match[1]], match[2], 'ng_fisico')
              })
            return
          }

          if (
            text.startsWith('ponta_cortada_pequena_confirmada:') ||
            text.startsWith('ponta_cortada_forte:')
          ) {
            addDetail(`defeito_ponta_${index + 1}`, translateTechnicalReason(text), 'ponta')
          }
        })
    } else {
      Object.entries(parsedMotivos).forEach(([key, value]) => {
        addDetail(key, value, 'motivos_json')
      })
    }
  }

  const directTechnicalFields = [
    'failure_category',
    'shape_similarity',
    'area_similarity',
    'hu_similarity',
    'current_area',
    'template_area',
    'area_diff',
    'current_perimeter',
    'template_perimeter',
    'perimeter_diff',
    'rotated_length',
    'template_length',
    'length_diff',
    'rotated_width',
    'template_width',
    'width_diff',
  ]

  directTechnicalFields.forEach((key) => {
    addDetail(key, insp[key], 'inspection')
  })

  return details
}

function getInspectionTimestamp(insp = {}) {
  return (
    insp.timestamp_fim ||
    insp.created_at ||
    insp.timestamp_inicio ||
    ''
  )
}

function getInspectionKey(insp = {}, index = 0) {
  return (
    insp.id ||
    insp.inspection_id ||
    `${insp.item_id || 'item'}-${getInspectionTimestamp(insp) || index}`
  )
}

function TableLoadingState() {
  return (
    <section
      className="inspections-table"
      aria-label="Inspeções visuais"
    >
      <div className="panel-header">
        <div className="panel-title">
          <h2>
            Inspeções Visuais — Tempo Real
          </h2>
        </div>
      </div>

      <div
        className="loading-state table-loading-state"
        role="status"
        aria-live="polite"
      >
        <div
          className="spinner"
          aria-hidden="true"
        />

        <p>
          Carregando inspeções...
        </p>
      </div>

    </section>
  )
}

export default function InspectionsTable({
  selectedModel = '',
  date = '',
  turno = '',
  resetAt = '',
}) {
  const [inspections, setInspections] = useState([])
  const [selectedSide, setSelectedSide] = useState('')
  const [selectedResult, setSelectedResult] = useState('')
  const [page, setPage] = useState(1)
  const [pagination, setPagination] = useState({total: 0, pages: 1})
  const requestVersion = useRef(0)
  useEffect(() => { setPage(1) }, [date, turno, selectedModel, resetAt, selectedSide, selectedResult])
  const [instanceNameMap, setInstanceNameMap] = useState({})
  const [loading, setLoading] = useState(true)
  const [lastUpdatedAt, setLastUpdatedAt] = useState(null)
  const [selectedInspection, setSelectedInspection] = useState(null)
  const [evidencePreview, setEvidencePreview] = useState(null)

  const wsRef = useRef(null)
  const wsRetryRef = useRef(0)
  const wsRetryTimerRef = useRef(null)
  const pollTimerRef = useRef(null)
  const mountedRef = useRef(false)
  const loadingRequestRef = useRef(false)

  const loadInstancesCatalog = useCallback(async () => {
    try {
      const instances = await getConfiguredInstances()
      const map = {}

      ;(Array.isArray(instances) ? instances : []).forEach(
        (instance) => {
          const instanceId =
            instance.instance_id ||
            instance.id

          if (!instanceId) {
            return
          }

          map[instanceId] =
            instance.name ||
            instance.line_name ||
            instanceId
        }
      )

      if (mountedRef.current) {
        setInstanceNameMap(map)
      }
    } catch (error) {
      console.error(
        'Erro ao carregar catálogo de instâncias:',
        error
      )
    }
  }, [])

  const loadInspections = useCallback(async () => {
    const version = ++requestVersion.current
    loadingRequestRef.current = true

    try {
      const data = await getInspectionPage({date, page, side: selectedSide, model: selectedModel, turno, resetAt, result: selectedResult})
      if (mountedRef.current && version === requestVersion.current) {
        setInspections(data.items)
        setPagination({total: data.total, pages: data.pages, sides: data.sides || []})
        if (data.page !== page) setPage(data.page)
        setLastUpdatedAt(new Date())
      }
    } catch (error) {
      console.error(
        'Erro ao carregar inspeções:',
        error
      )
    } finally {
      loadingRequestRef.current = false

      if (mountedRef.current) {
        setLoading(false)
      }
    }
  }, [
    date,
    resetAt,
    selectedSide,
    selectedResult,
    page,
    selectedModel,
    turno,
  ])

  const connectWs = useCallback(() => {
    if (!mountedRef.current) {
      return
    }

    if (
      wsRef.current &&
      (
        wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING
      )
    ) {
      return
    }

    const protocol =
      window.location.protocol === 'https:'
        ? 'wss'
        : 'ws'

    const host =
      window.location.hostname ||
      'localhost'

    try {
      const ws = new WebSocket(
        `${protocol}://${host}:8000/ws/global`
      )

      wsRef.current = ws

      ws.onopen = () => {
        wsRetryRef.current = 0
      }

      ws.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data)

          const validEvents = [
            'inspection_consolidated',
            'inspection_updated',
            'inspection_completed',
            'new_inspection',
          ]

          if (validEvents.includes(payload.type)) {
            loadInspections()
          }
        } catch {
          // Mensagens não JSON são ignoradas.
        }
      }

      ws.onerror = () => {
        // O polling permanece ativo como fallback.
      }

      ws.onclose = () => {
        wsRef.current = null

        if (!mountedRef.current) {
          return
        }

        const delay = Math.min(
          2000 * Math.pow(
            2,
            wsRetryRef.current
          ),
          MAX_WS_RETRY_DELAY_MS
        )

        wsRetryRef.current += 1

        wsRetryTimerRef.current =
          window.setTimeout(
            connectWs,
            delay
          )
      }
    } catch (error) {
      console.error(
        'Erro ao conectar WebSocket da tabela:',
        error
      )
    }
  }, [loadInspections])

  useEffect(() => {
    mountedRef.current = true

    loadInstancesCatalog()
    loadInspections()
    connectWs()

    pollTimerRef.current =
      window.setInterval(
        loadInspections,
        POLLING_INTERVAL_MS
      )

    return () => {
      mountedRef.current = false
      loadingRequestRef.current = false

      if (wsRetryTimerRef.current) {
        window.clearTimeout(
          wsRetryTimerRef.current
        )

        wsRetryTimerRef.current = null
      }

      if (pollTimerRef.current) {
        window.clearInterval(
          pollTimerRef.current
        )

        pollTimerRef.current = null
      }

      if (wsRef.current) {
        wsRef.current.onopen = null
        wsRef.current.onmessage = null
        wsRef.current.onerror = null
        wsRef.current.onclose = null
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [
    connectWs,
    loadInspections,
    loadInstancesCatalog,
  ])

  useEffect(() => {
    if (!selectedInspection) {
      return undefined
    }

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setSelectedInspection(null)
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    document.body.classList.add('inspection-modal-open')

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.body.classList.remove('inspection-modal-open')
    }
  }, [selectedInspection])

  const tableInformation = useMemo(() => {
    const information = [
      `Página ${page} de ${pagination.pages} · ${pagination.total} testes · mais recentes primeiro`,
    ]

    if (selectedModel) {
      information.push(
        `Modelo ${selectedModel}`
      )
    }

    if (resetAt) {
      information.push(
        'Reset visual ativo'
      )
    }

    if (lastUpdatedAt) {
      information.push(
        `Atualizado ${lastUpdatedAt.toLocaleTimeString(
          'pt-BR'
        )}`
      )
    }

    return information
  }, [
    page,
    pagination,
    inspections.length,
    lastUpdatedAt,
    resetAt,
    selectedModel,
  ])

  function openEvidencePreview(imageUrl, insp = {}) {
    setEvidencePreview({ imageUrl, itemId: insp.item_id || 'Evidência' })
  }

  function renderEvidenceButton(insp) {
    const imageUrl = buildEvidenceImageUrl(
      insp.evidence_path
    )

    const folderUrl = buildEvidenceFolderUrl(
      insp.evidence_path
    )

    if (!imageUrl && !folderUrl) {
      return (
        <span
          className="table-muted"
          aria-label="Sem evidência"
        >
          -
        </span>
      )
    }

    if (imageUrl) {
      return (
        <div className="evidence-cell">
          {normalizeStatus(insp.capilar_result || insp.resultado) === 'REPROVADO' && (
            <EvidenceThumbnail src={imageUrl} itemId={insp.item_id}
              onClick={() => openEvidencePreview(imageUrl, insp)} />
          )}
        <button
          type="button"
          className="evidence-link"
          title="Abrir evidência nesta tela"
          aria-label={`Abrir evidência do item ${insp.item_id || ''}`}
          onClick={() => openEvidencePreview(imageUrl, insp)}
        >
          Ver evidência
        </button>
        </div>
      )
    }

    return (
      <a
        href={folderUrl}
        target="_blank"
        rel="noopener noreferrer"
        className="evidence-link"
        title="Abrir galeria de evidências"
        aria-label={`Abrir galeria de evidências do item ${insp.item_id || ''}`}
      >
        Ver evidência
      </a>
    )
  }

  if (loading) {
    return <TableLoadingState />
  }

  return (
    <section
      className="inspections-table"
      aria-label="Inspeções visuais em tempo real"
    >
      <div style={{display: 'flex', gap: 16, flexWrap: 'wrap', marginBottom: 10}}>
        {(pagination.sides || []).map(item => <div key={item.side}>
          <strong>Lado {item.side}: {item.total} testes</strong>{' · '}
          Último: {String(item.latest).replace('T', ' ')}{' · '}
          <button onClick={() => setPage(item.first_page)}>Ir ao último {item.side} — página {item.first_page}</button>
        </div>)}
      </div>
      <div className="inspection-query-filters">
      <label>
        Lado consultado:{' '}
        <select value={selectedSide} onChange={event => {setInspections([]); setSelectedSide(event.target.value)}}>
          <option value="">Todos os lados — ordem de horário</option>
          <option value="A">Lado A — Linha 1</option>
          <option value="B">Lado B — Linha 2</option>
        </select>
      </label>
      <label>
        Resultado:
        <select value={selectedResult} onChange={event => {requestVersion.current++; setInspections([]); setPage(1); setSelectedResult(event.target.value)}}>
          <option value="">Todos os resultados</option>
          <option value="APROVADO">Somente aprovados</option>
          <option value="REPROVADO">Somente reprovados</option>
        </select>
      </label>
      </div>
      <div style={{display: 'flex', gap: 12, alignItems: 'center', marginBottom: 10}}>
        <button disabled={page <= 1} onClick={() => setPage(p => p-1)}>Anterior</button>
        <span>Página {page} de {pagination.pages} · {pagination.total} testes</span>
        <button disabled={page >= pagination.pages} onClick={() => setPage(p => p+1)}>Próxima</button>
      </div>
      <div className="panel-header">
        <div className="panel-title">
          <h2>
            Inspeções Visuais — Tempo Real
          </h2>

          <span
            className="live-indicator pulse"
            aria-label="Atualização em tempo real ativa"
          >
            LIVE
          </span>
        </div>

        <div
          className="table-info"
          aria-live="polite"
        >
          {tableInformation.map(
            (information, index) => (
              <React.Fragment
                key={information}
              >
                {index > 0 && (
                  <span
                    className="table-info-separator"
                    aria-hidden="true"
                  >
                    |
                  </span>
                )}

                <span>
                  {information}
                </span>
              </React.Fragment>
            )
          )}
        </div>
      </div>

      <div
        className="table-container"
        tabIndex={0}
        role="region"
        aria-label="Tabela rolável de inspeções"
      >
        <table className="inspections-table-content">
          <thead>
            <tr>
              <th scope="col">Item ID</th>
              <th scope="col">Linha / Lado</th>
              <th scope="col">Resultado</th>
              <th scope="col">Detalhes</th>
              <th scope="col">Confiança</th>
              <th scope="col">Data / Hora</th>
              <th scope="col">Evidência</th>
            </tr>
          </thead>

          <tbody>
            {inspections.map(
              (insp, index) => {
                const result =
                  normalizeStatus(
                    insp.capilar_result ||
                    insp.teste_capilar ||
                    insp.resultado
                  )

                const reason =
                  getFailureReason(insp)

                const rowTitle =
                  result === 'REPROVADO' &&
                  reason
                    ? `Motivo: ${reason}`
                    : undefined

                return (
                  <tr
                    key={getInspectionKey(
                      insp,
                      index
                    )}
                    className={
                      result === 'REPROVADO'
                        ? 'inspection-row-rejected'
                        : result === 'APROVADO'
                          ? 'inspection-row-approved'
                          : 'inspection-row-pending'
                    }
                    title={rowTitle}
                  >
                    <td
                      data-label="Item ID"
                      className="item-id-cell"
                    >
                      <strong>
                        {getDisplayItemId(insp)}
                      </strong>
                    </td>

                    <td
                      data-label="Linha / Lado"
                      className="line-side-cell"
                    >
                      <span className="linha-badge">
                        {getLineLabel(
                          insp,
                          instanceNameMap
                        )}
                      </span>

                      <span className="side-badge">
                        {getSideLabel(insp)}
                      </span>
                    </td>

                    <td data-label="Resultado">
                      <span
                        className={`badge resultado-final ${getBadgeClass(result)}`}
                      >
                        {result}
                      </span>
                    </td>

                    <td
                      data-label="Detalhes"
                      className="failure-reason-cell"
                    >
                      {result === 'REPROVADO' ? (
                        <button
                          type="button"
                          className="inspection-details-button"
                          onClick={() =>
                            setSelectedInspection({
                              ...insp,
                              normalizedResult: result,
                              normalizedReason:
                                reason || 'Motivo não informado pela inspeção.',
                            })
                          }
                        >
                          Ver detalhes
                        </button>
                      ) : (
                        <span className="table-muted">-</span>
                      )}
                    </td>

                    <td data-label="Confiança">
                      <span className="confidence-value">
                        {formatConfidence(
                          insp.confidence
                        )}
                      </span>
                    </td>

                    <td
                      data-label="Data / Hora"
                      className="timestamp"
                    >
                      {formatDateTime(
                        getInspectionTimestamp(
                          insp
                        )
                      )}
                    </td>

                    <td data-label="Evidência">
                      {renderEvidenceButton(
                        insp
                      )}
                    </td>
                  </tr>
                )
              }
            )}
          </tbody>
        </table>

        {inspections.length === 0 && (
          <div
            className="empty-state"
            role="status"
          >
            <strong>
              Nenhuma inspeção encontrada
            </strong>

            <p>
              Não existem registros para os filtros atuais.
            </p>
          </div>
        )}
      </div>

      {evidencePreview && <EvidencePreview evidence={evidencePreview}
        onClose={() => setEvidencePreview(null)} />}

      {selectedInspection && (
        <div
          className="inspection-details-modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setSelectedInspection(null)
            }
          }}
        >
          <section
            className="inspection-details-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="inspection-details-title"
          >
            <header className="inspection-details-modal-header">
              <div>
                <span className="inspection-details-eyebrow">
                  INSPEÇÃO REPROVADA
                </span>

                <h2 id="inspection-details-title">
                  Detalhes da reprovação
                </h2>
              </div>

              <button
                type="button"
                className="inspection-details-close"
                onClick={() => setSelectedInspection(null)}
                aria-label="Fechar detalhes da inspeção"
              >
                ×
              </button>
            </header>

            <div className="inspection-details-grid">
              <div className="inspection-details-field">
                <span>Item ID</span>
                <strong>{getDisplayItemId(selectedInspection)}</strong>
              </div>

              <div className="inspection-details-field">
                <span>Modelo</span>
                <strong>
                  {extractInspectionModel(selectedInspection) || '-'}
                </strong>
              </div>

              <div className="inspection-details-field">
                <span>Linha</span>
                <strong>
                  {getLineLabel(selectedInspection, instanceNameMap)}
                </strong>
              </div>

              <div className="inspection-details-field">
                <span>Lado</span>
                <strong>{getSideLabel(selectedInspection)}</strong>
              </div>

              <div className="inspection-details-field">
                <span>Turno</span>
                <strong>{selectedInspection.turno || '-'}</strong>
              </div>

              <div className="inspection-details-field">
                <span>Resultado</span>
                <strong className="inspection-details-result">
                  {selectedInspection.normalizedResult || 'REPROVADO'}
                </strong>
              </div>

              <div className="inspection-details-field">
                <span>Confiança</span>
                <strong>
                  {formatConfidence(selectedInspection.confidence)}
                </strong>
              </div>

              <div className="inspection-details-field">
                <span>Tempo da inspeção</span>
                <strong>
                  {formatDuration(
                    selectedInspection.inspection_duration_ms
                  )}
                </strong>
              </div>

              <div className="inspection-details-field inspection-details-field-wide">
                <span>Data e hora</span>
                <strong>
                  {formatDateTime(
                    getInspectionTimestamp(selectedInspection)
                  )}
                </strong>
              </div>
            </div>

            {buildTechnicalSummary(selectedInspection).length > 0 ? (
              <div className="inspection-diagnosis-sections">
                {buildTechnicalSummary(selectedInspection).map((section) => (
                  <section
                    key={section.key}
                    className={`inspection-diagnosis-card ${section.tone}`}
                  >
                    <h3>{section.title}</h3>

                    <div className="inspection-diagnosis-list">
                      {section.items.map((item) => (
                        <div
                          key={item.identity}
                          className="inspection-diagnosis-item"
                        >
                          <span>{item.label}</span>
                          {item.value && <strong>{item.value}</strong>}
                        </div>
                      ))}
                    </div>
                  </section>
                ))}
              </div>
            ) : (
              <div className="inspection-details-reason">
                <span>Motivo completo da reprovação</span>

                <p>
                  {selectedInspection.normalizedReason ||
                    'Motivo não informado pela inspeção.'}
                </p>
              </div>
            )}

            {collectTechnicalDetails(selectedInspection).length > 0 && (
              <div className="inspection-technical-details">
                <div className="inspection-technical-details-heading">
                  <span>Dados técnicos registrados</span>
                  <small>
                    Valores recebidos diretamente da inspeção
                  </small>
                </div>

                <div className="inspection-technical-details-grid">
                  {collectTechnicalDetails(selectedInspection).map(
                    (detail) => (
                      <div
                        key={detail.key}
                        className="inspection-technical-detail"
                      >
                        <span>{detail.label}</span>
                        <strong>{detail.value}</strong>
                      </div>
                    )
                  )}
                </div>
              </div>
            )}

            <footer className="inspection-details-modal-footer">
              <button
                type="button"
                className="inspection-details-secondary"
                onClick={() => setSelectedInspection(null)}
              >
                Fechar
              </button>

              {renderEvidenceButton(selectedInspection)}
            </footer>
          </section>
        </div>
      )}

    </section>
  )
}
