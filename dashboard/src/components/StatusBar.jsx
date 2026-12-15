import React, { useEffect, useMemo, useState } from 'react'

import {ELGIN_SHIFTS, determineElginShift} from '../productionShifts'
const loadShiftConfig = () => ELGIN_SHIFTS
const determineTurno = determineElginShift

function normalizeStatusText(status) {
  const text = String(status || '').trim()

  return text || 'AGUARDANDO STATUS DO SISTEMA'
}

function normalizeOperationalText(value) {
  return String(value || '').trim().toUpperCase()
}

function getStatusTone(status = '', statusColor = '') {
  const normalized = normalizeOperationalText(status)

  if (
    normalized.includes('ERRO') ||
    normalized.includes('OFFLINE') ||
    normalized.includes('SEM_FRAME') ||
    normalized.includes('SEM FRAME') ||
    normalized.includes('CRÍTICO') ||
    normalized.includes('CRITICO')
  ) {
    return 'danger'
  }

  if (
    normalized.includes('ATENÇÃO') ||
    normalized.includes('ATENCAO') ||
    normalized.includes('POLLING') ||
    normalized.includes('RECONECTANDO') ||
    normalized.includes('INSTÁVEL') ||
    normalized.includes('INSTAVEL')
  ) {
    return 'warning'
  }

  if (
    normalized.includes('ONLINE') ||
    normalized.includes('SISTEMA OK') ||
    normalized === 'OK' ||
    normalized.includes('ATUALIZAÇÃO') ||
    normalized.includes('ATUALIZACAO')
  ) {
    return 'success'
  }

  if (statusColor) {
    return 'custom'
  }

  return 'neutral'
}

function StatusChip({
  label,
  value,
  className = '',
}) {
  if (!value) {
    return null
  }

  return (
    <div className={`status-chip ${className}`.trim()}>
      <span className="status-label">
        {label}
      </span>

      <strong title={String(value)}>
        {value}
      </strong>
    </div>
  )
}

export default function StatusBar({
  status,
  statusColor,
  lineStatus = '',
  cameraStatus = '',
  activeModel = '',
}) {
  const [currentTime, setCurrentTime] = useState(() => new Date())
  const [turno, setTurno] = useState(() => determineTurno())

  useEffect(() => {
    const updateClock = () => {
      const now = new Date()

      setCurrentTime(now)
      setTurno(determineTurno(now))
    }

    updateClock()

    const timer = window.setInterval(updateClock, 1000)

    const handleStorageChange = (event) => {
      if (event.key === 'shiftConfig') {
        updateClock()
      }
    }

    const handleShiftConfigUpdate = () => {
      updateClock()
    }

    window.addEventListener('storage', handleStorageChange)
    window.addEventListener(
      'tubovision:shift-config-updated',
      handleShiftConfigUpdate
    )

    return () => {
      window.clearInterval(timer)
      window.removeEventListener('storage', handleStorageChange)
      window.removeEventListener(
        'tubovision:shift-config-updated',
        handleShiftConfigUpdate
      )
    }
  }, [])

  const normalizedStatus = normalizeStatusText(status)

  const tone = useMemo(
    () => getStatusTone(normalizedStatus, statusColor),
    [normalizedStatus, statusColor]
  )

  const normalizedLineStatus = normalizeOperationalText(lineStatus)
  const normalizedCameraStatus = normalizeOperationalText(cameraStatus)

  const dateString = currentTime.toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  })

  const timeString = currentTime.toLocaleTimeString('pt-BR', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })

  const customStyle =
    tone === 'custom' && statusColor
      ? { color: statusColor }
      : undefined

  return (
    <section
      className={`status-bar operational-status-bar ${tone}`}
      aria-label="Status operacional do sistema"
      aria-live="polite"
    >
      <div className="status-main">
        <span
          className={`heartbeat status-dot ${tone}`}
          aria-hidden="true"
        />

        <div className="status-message-group">
          <span className="status-caption">
            STATUS DO SISTEMA
          </span>

          <span
            id="status"
            className="status-message"
            style={customStyle}
            title={normalizedStatus}
          >
            {normalizedStatus}
          </span>
        </div>
      </div>

      <div className="status-details">
        <StatusChip
          label="Linha"
          value={normalizedLineStatus}
          className="status-line-chip"
        />

        <StatusChip
          label="Câmera"
          value={normalizedCameraStatus}
          className={`status-camera-chip ${
            normalizedCameraStatus === 'ONLINE'
              ? 'online'
              : normalizedCameraStatus
                ? 'offline'
                : ''
          }`}
        />

        <StatusChip
          label="Modelo"
          value={activeModel}
          className="status-model-chip"
        />

        <StatusChip
          label="Data"
          value={dateString}
        />

        <StatusChip
          label="Horário"
          value={timeString}
          className="status-clock-chip"
        />

        <StatusChip
          label="Turno atual"
          value={`T${turno}`}
          className="status-turno-chip"
        />
      </div>
    </section>
  )
}