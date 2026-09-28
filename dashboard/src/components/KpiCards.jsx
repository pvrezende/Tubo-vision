import React from 'react'

function clampPercent(value) {
  const number = Number(value)

  if (!Number.isFinite(number)) {
    return 0
  }

  return Math.min(100, Math.max(0, number))
}

function formatInteger(value) {
  return Number(value || 0).toLocaleString('pt-BR')
}

function getEfficiencyTone(efficiency) {
  if (efficiency >= 90) return 'success'
  if (efficiency >= 80) return 'warning'
  return 'danger'
}

function getCameraTone(status) {
  const normalized = String(status || '').trim().toUpperCase()

  if (normalized === 'ONLINE') return 'success'
  if (normalized === 'RECONECTANDO' || normalized === 'INSTAVEL') return 'warning'
  return 'danger'
}

export default function KpiCards({
  kpis = {},
  loading = false,
  turno = 'AUTO',
  operational = {},
  runtimeLines = [],
}) {
  const operationalKpis = operational?.kpis || {}
  const current = operational?.current || {}

  const aprovadoVisao = Number(
    operationalKpis.vision_ok ??
    kpis.visao_aprovado ??
    kpis.aprovado ??
    0
  )

  const reprovadoVisao = Number(
    operationalKpis.vision_ng ??
    kpis.visao_reprovado ??
    kpis.reprovado_visao ??
    0
  )

  const totalVisao = Number(
    operationalKpis.total_tested ??
    kpis.visao_total ??
    kpis.total ??
    (aprovadoVisao + reprovadoVisao)
  )

  const eficienciaVisao = Number(
    operationalKpis.vision_efficiency ??
    kpis.visao_eficiencia ??
    kpis.eficiencia ??
    (
      totalVisao > 0
        ? (aprovadoVisao / totalVisao) * 100
        : 0
    )
  )

  const linhasAtivas = Number(
    operationalKpis.online_lines ??
    kpis.linhas_ativas ??
    0
  )

  const runtime = Array.isArray(runtimeLines)
    ? runtimeLines
    : []

  const primaryLine =
    runtime.find((line) => line?.online) ||
    runtime[0] ||
    {}

  const cameraStatus = String(
    primaryLine.camera_status || 'OFFLINE'
  ).toUpperCase()

  const cameraFps = Number(
    primaryLine.camera_fps ?? 0
  )

  const activeModel =
    current.active_model ||
    primaryLine.active_model ||
    '-'

  const okRate = totalVisao > 0
    ? (aprovadoVisao / totalVisao) * 100
    : 0

  const ngRate = totalVisao > 0
    ? (reprovadoVisao / totalVisao) * 100
    : 0

  const efficiencyTone = getEfficiencyTone(eficienciaVisao)
  const cameraTone = getCameraTone(cameraStatus)

  const cards = [
    {
      id: 'card-aprovado-visao',
      label: 'OK VISÃO',
      trend: 'Aprovados na inspeção visual',
      value: formatInteger(aprovadoVisao),
      progress: clampPercent(okRate),
      tone: 'success',
    },
    {
      id: 'card-reprovado-visao',
      label: 'NG VISÃO',
      trend: 'Reprovados na inspeção visual',
      value: formatInteger(reprovadoVisao),
      progress: clampPercent(ngRate),
      tone: 'danger',
    },
    {
      id: 'card-total-testados',
      label: 'TOTAL TESTADOS',
      trend: 'OK visão + NG visão',
      value: formatInteger(totalVisao),
      progress: totalVisao > 0 ? 100 : 0,
      tone: 'primary',
    },
    {
      id: 'card-eficiencia',
      label: 'EFICIÊNCIA VISÃO',
      trend: `Turno ${turno || 'AUTO'} | Inspeção`,
      value: `${Number.isFinite(eficienciaVisao) ? eficienciaVisao.toFixed(1) : '0.0'}%`,
      progress: clampPercent(eficienciaVisao),
      tone: efficiencyTone,
    },
    {
      id: 'card-linhas',
      label: 'LINHAS ONLINE',
      trend: 'Instâncias respondendo',
      value: formatInteger(linhasAtivas),
      progress: linhasAtivas > 0 ? 100 : 0,
      tone: linhasAtivas > 0 ? 'success' : 'danger',
    },
    {
      id: 'card-camera',
      label: 'CÂMERA',
      trend: cameraFps > 0
        ? `${cameraFps.toFixed(1)} FPS`
        : `Modelo ${activeModel}`,
      value: cameraStatus,
      progress: cameraStatus === 'ONLINE' ? 100 : 35,
      tone: cameraTone,
    },
  ]

  return (
    <section className={`kpi-cards-grid ${loading ? 'loading' : ''}`}>
      {cards.map((card) => (
        <article
          key={card.id}
          id={card.id}
          className={`kpi-card ${card.tone}`}
        >
          <div className="kpi-card-header">
            <span className="kpi-label">
              {card.label}
            </span>

            <span className="kpi-trend">
              {card.trend}
            </span>
          </div>

          <div className="kpi-value">
            {card.value}
          </div>

          <div
            className="kpi-progress"
            role="progressbar"
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={Math.round(card.progress)}
          >
            <span
              className="kpi-progress-bar"
              style={{ width: `${card.progress}%` }}
            />
          </div>
        </article>
      ))}

      <style>{`
        .kpi-cards-grid {
          display: grid;
          grid-template-columns: repeat(6, minmax(0, 1fr));
          gap: 0.75rem;
          margin-bottom: 1rem;
        }

        .kpi-cards-grid.loading {
          opacity: 0.72;
          pointer-events: none;
        }

        .kpi-card {
          min-width: 0;
          min-height: 124px;
          padding: 1rem;
          border: 1px solid #cbd5e1;
          border-radius: 12px;
          background: #ffffff;
          box-shadow: 0 1px 4px rgba(15, 23, 42, 0.12);
          transition:
            transform 160ms ease,
            box-shadow 160ms ease;
        }

        .kpi-card:hover {
          transform: translateY(-1px);
          box-shadow: 0 5px 14px rgba(15, 23, 42, 0.12);
        }

        .kpi-card-header {
          display: flex;
          min-width: 0;
          flex-direction: column;
          gap: 0.25rem;
        }

        .kpi-label {
          overflow: hidden;
          color: #1f2937;
          font-size: 0.92rem;
          font-weight: 900;
          letter-spacing: 0.025em;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .kpi-trend {
          overflow: hidden;
          color: #64748b;
          font-family: Consolas, monospace;
          font-size: 0.72rem;
          font-weight: 700;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .kpi-value {
          margin-top: 0.8rem;
          overflow: hidden;
          color: #111827;
          font-size: 1.85rem;
          font-weight: 900;
          line-height: 1;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .kpi-progress {
          height: 5px;
          margin-top: 0.85rem;
          overflow: hidden;
          border-radius: 999px;
          background: #e2e8f0;
        }

        .kpi-progress-bar {
          display: block;
          height: 100%;
          border-radius: inherit;
          background: #0ea5e9;
          transition: width 250ms ease;
        }

        .kpi-card.success {
          border-color: #a7f3d0;
        }

        .kpi-card.success .kpi-trend,
        .kpi-card.success .kpi-value {
          color: #047857;
        }

        .kpi-card.success .kpi-progress-bar {
          background: #10b981;
        }

        .kpi-card.danger {
          border-color: #fecaca;
        }

        .kpi-card.danger .kpi-trend,
        .kpi-card.danger .kpi-value {
          color: #b91c1c;
        }

        .kpi-card.danger .kpi-progress-bar {
          background: #ef4444;
        }

        .kpi-card.warning {
          border-color: #fde68a;
        }

        .kpi-card.warning .kpi-trend,
        .kpi-card.warning .kpi-value {
          color: #b45309;
        }

        .kpi-card.warning .kpi-progress-bar {
          background: #f59e0b;
        }

        .kpi-card.primary {
          border-color: #bae6fd;
        }

        .kpi-card.primary .kpi-trend,
        .kpi-card.primary .kpi-value {
          color: #0369a1;
        }

        .kpi-card.primary .kpi-progress-bar {
          background: #0ea5e9;
        }

        @media (max-width: 1400px) {
          .kpi-cards-grid {
            grid-template-columns: repeat(3, minmax(0, 1fr));
          }
        }

        @media (max-width: 900px) {
          .kpi-cards-grid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
          }
        }

        @media (max-width: 600px) {
          .kpi-cards-grid {
            grid-template-columns: 1fr;
          }
        }
      `}</style>
    </section>
  )
}
