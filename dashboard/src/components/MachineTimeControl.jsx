import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  getMachineStopReasons,
  getMachineTimeCurrent,
  getMachineTimeHistory,
  getMachineTimeSummary,
  updateMachineStopReason,
} from '../api'

const STATE_LABELS = {
  EM_PRODUCAO: 'Máquina ligada / em produção',
  MAQUINA_PARADA: 'Máquina parada',
  EM_MANUTENCAO: 'Em manutenção',
  MAQUINA_DESLIGADA: 'Máquina desligada',
  ESTADO_ELETRICO_INCONSISTENTE: 'Estado elétrico inconsistente',
}

function formatDuration(value) {
  const seconds = Math.max(0, Math.floor(Number(value) || 0))
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainingSeconds = seconds % 60

  const time = `${String(hours).padStart(2, '0')}h ${String(minutes).padStart(2, '0')}min ${String(remainingSeconds).padStart(2, '0')}s`

  if (days <= 0) return time
  return `${days} ${days === 1 ? 'dia' : 'dias'} ${time}`
}

function formatDateTime(value) {
  if (!value) return '-'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime())
    ? String(value)
    : parsed.toLocaleString('pt-BR')
}

export default function MachineTimeControl({ date, turno = '' }) {
  const [current, setCurrent] = useState([])
  const [summary, setSummary] = useState({ totals_seconds: {} })
  const [history, setHistory] = useState([])
  const [reasons, setReasons] = useState([])
  const [selectedPeriod, setSelectedPeriod] = useState(null)
  const [reason, setReason] = useState('')
  const [detail, setDetail] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [clockNow, setClockNow] = useState(() => Date.now())
  const [snapshotAt, setSnapshotAt] = useState(() => Date.now())

  const load = useCallback(async () => {
    try {
      setError('')

      const [currentData, summaryData, historyData, reasonsData] = await Promise.all([
        getMachineTimeCurrent(),
        getMachineTimeSummary({ date, turno }),
        getMachineTimeHistory({ date, turno }),
        getMachineStopReasons(),
      ])

      const receivedAt = Date.now()
      const normalizedCurrent = Array.isArray(currentData) ? currentData : []

      setCurrent(normalizedCurrent)
      setSummary(summaryData || { totals_seconds: {} })
      setHistory(Array.isArray(historyData) ? historyData : [])
      setReasons(Array.isArray(reasonsData?.reasons) ? reasonsData.reasons : [])
      setSnapshotAt(receivedAt)
      setClockNow(receivedAt)

      const pending = normalizedCurrent.find(
        item => item.state === 'MAQUINA_PARADA' && item.reason_pending
      )

      setSelectedPeriod(previous => {
        if (!pending) return null
        if (previous?.id === pending.id) return previous
        return pending
      })
    } catch (err) {
      setError(`Não foi possível carregar o controle de tempo: ${err.message}`)
    } finally {
      setLoading(false)
    }
  }, [date, turno])

  useEffect(() => {
    load()

    const poll = window.setInterval(load, 5000)
    const clock = window.setInterval(() => setClockNow(Date.now()), 1000)

    return () => {
      window.clearInterval(poll)
      window.clearInterval(clock)
    }
  }, [load])

  const elapsedSinceSnapshot = useMemo(
    () => Math.max(0, Math.floor((clockNow - snapshotAt) / 1000)),
    [clockNow, snapshotAt]
  )

  const currentBySide = useMemo(() => {
    const map = { A: null, B: null }

    current.forEach(item => {
      if (!item?.side) return
      map[String(item.side).toUpperCase()] = item
    })

    return map
  }, [current])

  const liveTotals = useMemo(() => {
    const totals = { ...(summary?.totals_seconds || {}) }

    current.forEach(item => {
      if (!item?.state) return
      totals[item.state] = Number(totals[item.state] || 0) + elapsedSinceSnapshot
    })

    return totals
  }, [summary, current, elapsedSinceSnapshot])

  function getLiveCurrentDuration(item) {
    if (!item) return 0
    return Number(item.duration_seconds || 0) + elapsedSinceSnapshot
  }

  async function saveReason(event) {
    event.preventDefault()
    if (!selectedPeriod || !reason) return

    setSaving(true)
    setError('')

    try {
      await updateMachineStopReason(selectedPeriod.id, reason, detail)
      setSelectedPeriod(null)
      setReason('')
      setDetail('')
      await load()
    } catch (err) {
      setError(`Não foi possível salvar o motivo: ${err.message}`)
    } finally {
      setSaving(false)
    }
  }

  const hasMachineSignal = current.length > 0

  function renderSummaryValue(state) {
    return hasMachineSignal
      ? formatDuration(liveTotals[state])
      : 'Indisponível'
  }

  return (
    <section className="machine-time-page">
      <header className="machine-time-header">
        <div>
          <span className="dashboard-results-eyebrow">OPERAÇÃO</span>
          <h2>Controle de tempo da máquina</h2>
          <p>Tempo real de produção, paradas, manutenção e máquina desligada.</p>
        </div>

        <button type="button" className="btn-reset-day" onClick={load}>
          Atualizar
        </button>
      </header>

      {error && (
        <div className="machine-time-error" role="alert">
          {error}
        </div>
      )}

      {!loading && !hasMachineSignal && (
        <div className="machine-system-offline-banner" role="status">
          <div className="machine-system-offline-icon" aria-hidden="true">!</div>
          <div>
            <strong>Sistema de inspeção desligado</strong>
            <p>
              Não foi recebido sinal do TuboVision. Abra o sistema de inspeção
              para visualizar os sinais e o estado atual da máquina.
            </p>
          </div>
        </div>
      )}

      <div className={`machine-time-summary-grid ${!hasMachineSignal ? 'is-unavailable' : ''}`}>
        <article>
          <span>Máquina ligada</span>
          <strong>{renderSummaryValue('EM_PRODUCAO')}</strong>
        </article>
        <article>
          <span>Máquina parada</span>
          <strong>{renderSummaryValue('MAQUINA_PARADA')}</strong>
        </article>
        <article>
          <span>Em manutenção</span>
          <strong>{renderSummaryValue('EM_MANUTENCAO')}</strong>
        </article>
        <article>
          <span>Máquina desligada</span>
          <strong>{renderSummaryValue('MAQUINA_DESLIGADA')}</strong>
        </article>
        <article>
          <span>Quantidade de paradas</span>
          <strong>{hasMachineSignal ? Number(summary.stop_count || 0) : 'Indisponível'}</strong>
        </article>
        <article>
          <span>Motivos pendentes</span>
          <strong>{hasMachineSignal ? Number(summary.pending_reasons || 0) : 'Indisponível'}</strong>
        </article>
      </div>

      <div className="machine-side-grid">
        {['A', 'B'].map(side => {
          const item = currentBySide[side]

          return (
            <article
              className={`machine-side-card state-${String(item?.state || 'offline').toLowerCase()}`}
              key={side}
            >
              <div className="machine-side-title">
                <h3>Lado {side}</h3>
                <span>
                  {item
                    ? STATE_LABELS[item.state] || item.state
                    : 'Sistema desligado'}
                </span>
              </div>

              {!item && (
                <p className="machine-side-offline-message">
                  Aguardando o TuboVision ser aberto para receber os sinais deste lado.
                </p>
              )}

              <dl>
                <div>
                  <dt>Início do estado</dt>
                  <dd>{item ? formatDateTime(item.started_at) : '--'}</dd>
                </div>
                <div>
                  <dt>Tempo atual</dt>
                  <dd>{item ? formatDuration(getLiveCurrentDuration(item)) : '--'}</dd>
                </div>
                <div>
                  <dt>Sinais</dt>
                  <dd>
                    {item
                      ? `V:${item.green_running ?? '-'} A:${item.yellow_stopped ?? '-'} R:${item.red_maintenance ?? '-'}`
                      : 'Indisponíveis'}
                  </dd>
                </div>
                <div>
                  <dt>Motivo</dt>
                  <dd>
                    {item
                      ? item.stop_reason || (item.reason_pending ? 'PENDENTE' : '-')
                      : '--'}
                  </dd>
                </div>
              </dl>

              {item?.state === 'MAQUINA_PARADA' && item?.reason_pending && (
                <button
                  type="button"
                  className="machine-reason-button"
                  onClick={() => setSelectedPeriod(item)}
                >
                  Informar motivo da parada
                </button>
              )}
            </article>
          )
        })}
      </div>

      <section className="machine-history-panel">
        <h3>Histórico do período selecionado</h3>

        {loading ? (
          <p>Carregando...</p>
        ) : (
          <div className="machine-history-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Lado</th>
                  <th>Estado</th>
                  <th>Início</th>
                  <th>Fim</th>
                  <th>Duração</th>
                  <th>Motivo</th>
                </tr>
              </thead>
              <tbody>
                {history.map(item => {
                  const isCurrent = !item.finished_at
                  const duration = Number(item.duration_seconds || 0)
                    + (isCurrent ? elapsedSinceSnapshot : 0)

                  return (
                    <tr key={item.id}>
                      <td>{item.side}</td>
                      <td>{STATE_LABELS[item.state] || item.state}</td>
                      <td>{formatDateTime(item.started_at)}</td>
                      <td>{formatDateTime(item.finished_at)}</td>
                      <td>{formatDuration(duration)}</td>
                      <td>{item.stop_reason || (item.reason_pending ? 'Pendente' : '-')}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selectedPeriod && (
        <div className="machine-reason-overlay" role="dialog" aria-modal="true">
          <form className="machine-reason-modal" onSubmit={saveReason}>
            <h3>Motivo da parada — Lado {selectedPeriod.side}</h3>
            <p>A contagem começou em {formatDateTime(selectedPeriod.started_at)}.</p>

            <label>
              Motivo
              <select
                value={reason}
                onChange={event => setReason(event.target.value)}
                required
              >
                <option value="">Selecione...</option>
                {reasons.map(item => (
                  <option key={item} value={item}>{item}</option>
                ))}
              </select>
            </label>

            {reason === 'Outro motivo' && (
              <label>
                Detalhamento
                <textarea
                  value={detail}
                  onChange={event => setDetail(event.target.value)}
                  required
                  rows="4"
                />
              </label>
            )}

            <div className="machine-reason-actions">
              <button
                type="button"
                className="btn-reset-day"
                onClick={() => setSelectedPeriod(null)}
              >
                Cancelar
              </button>

              <button type="submit" className="btn-glow" disabled={saving}>
                {saving ? 'Salvando...' : 'Salvar motivo'}
              </button>
            </div>
          </form>
        </div>
      )}
    </section>
  )
}
