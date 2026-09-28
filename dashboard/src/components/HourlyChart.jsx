import React, {
  useEffect,
  useMemo,
  useRef,
} from 'react'
import Chart from 'chart.js/auto'

const UI = {
  colors: {
    success: '#10b981',
    danger: '#ef4444',
    warning: '#f59e0b',
    muted: '#64748b',
    grid: 'rgba(148, 163, 184, 0.16)',
    axis: 'rgba(148, 163, 184, 0.28)',
    tooltip: 'rgba(15, 23, 42, 0.96)',
  },
}

const MONO_FONT =
  'JetBrains Mono, Consolas, monospace'

function safeNumber(value, fallback = 0) {
  const number = Number(value)

  return Number.isFinite(number)
    ? number
    : fallback
}

function normalizeLabel(row = {}) {
  const value =
    row.horario_exato ||
    row.hora ||
    row.hour ||
    '-'

  return String(value).trim() || '-'
}

function normalizeRows(data = []) {
  return (Array.isArray(data) ? data : [])
    .map((row) => {
      const aprovado = Math.max(
        0,
        safeNumber(
          row.aprovado ??
          row.ok ??
          0
        )
      )

      const reprovado = Math.max(
        0,
        safeNumber(
          row.reprovado ??
          row.ng ??
          0
        )
      )

      const calculatedTotal =
        aprovado + reprovado

      const total = Math.max(
        0,
        safeNumber(
          row.total,
          calculatedTotal
        )
      )

      const calculatedEfficiency =
        total > 0
          ? (aprovado / total) * 100
          : 0

      const efficiency = Math.min(
        100,
        Math.max(
          0,
          safeNumber(
            row.eficiencia,
            calculatedEfficiency
          )
        )
      )

      return {
        label: normalizeLabel(row),
        aprovado,
        reprovado,
        total,
        eficiencia: efficiency,
      }
    })
    .filter((row) => row.label !== '-')
}

function buildChartRows(rows) {
  const chartRows = [...rows]

  /*
   * O Chart.js desenha melhor a linha com pelo menos
   * dois pontos. O segundo ponto visual não altera
   * os dados reais exibidos no tooltip.
   */
  if (chartRows.length === 1) {
    chartRows.push({
      ...chartRows[0],
      synthetic: true,
    })
  }

  return chartRows
}

function getResponsiveChartSettings(width) {
  if (width <= 520) {
    return {
      legendPosition: 'bottom',
      legendAlign: 'center',
      legendFontSize: 9,
      legendPadding: 10,
      pointRadius: 2,
      hoverRadius: 5,
      tickFontSize: 9,
      maxTicksLimit: 6,
      maxRotation: 45,
      showAxisTitles: false,
      tooltipPadding: 9,
      tooltipTitleSize: 10,
      tooltipBodySize: 9,
    }
  }

  if (width <= 900) {
    return {
      legendPosition: 'top',
      legendAlign: 'center',
      legendFontSize: 9,
      legendPadding: 12,
      pointRadius: 3,
      hoverRadius: 5,
      tickFontSize: 9,
      maxTicksLimit: 9,
      maxRotation: 35,
      showAxisTitles: false,
      tooltipPadding: 10,
      tooltipTitleSize: 11,
      tooltipBodySize: 10,
    }
  }

  if (width <= 1400) {
    return {
      legendPosition: 'top',
      legendAlign: 'end',
      legendFontSize: 9,
      legendPadding: 13,
      pointRadius: 3,
      hoverRadius: 5,
      tickFontSize: 9,
      maxTicksLimit: 12,
      maxRotation: 25,
      showAxisTitles: true,
      tooltipPadding: 11,
      tooltipTitleSize: 11,
      tooltipBodySize: 10,
    }
  }

  return {
    legendPosition: 'top',
    legendAlign: 'end',
    legendFontSize: 10,
    legendPadding: 16,
    pointRadius: 4,
    hoverRadius: 6,
    tickFontSize: 10,
    maxTicksLimit: 16,
    maxRotation: 20,
    showAxisTitles: true,
    tooltipPadding: 12,
    tooltipTitleSize: 12,
    tooltipBodySize: 11,
  }
}

function getChartWidth(canvas) {
  const parentWidth =
    canvas?.parentElement?.clientWidth

  if (
    Number.isFinite(parentWidth) &&
    parentWidth > 0
  ) {
    return parentWidth
  }

  if (
    typeof window !== 'undefined'
  ) {
    return window.innerWidth
  }

  return 1366
}

export default function HourlyChart({
  data = [],
  height,
}) {
  const containerRef = useRef(null)
  const canvasRef = useRef(null)
  const chartRef = useRef(null)
  const resizeObserverRef = useRef(null)
  const resizeFrameRef = useRef(null)

  const rows = useMemo(
    () => normalizeRows(data),
    [data]
  )

  useEffect(() => {
    const canvas = canvasRef.current

    if (!canvas || rows.length === 0) {
      return undefined
    }

    const context = canvas.getContext('2d')

    if (!context) {
      return undefined
    }

    const chartRows = buildChartRows(rows)
    const width = getChartWidth(canvas)
    const responsive =
      getResponsiveChartSettings(width)

    const gradientHeight =
      canvas.parentElement?.clientHeight ||
      safeNumber(height, 320)

    const approvedGradient =
      context.createLinearGradient(
        0,
        0,
        0,
        Math.max(230, gradientHeight)
      )

    approvedGradient.addColorStop(
      0,
      'rgba(16, 185, 129, 0.24)'
    )

    approvedGradient.addColorStop(
      1,
      'rgba(16, 185, 129, 0.02)'
    )

    const labels = chartRows.map(
      (row) => row.label
    )

    const chartData = {
      labels,
      datasets: [
        {
          label: 'OK VISÃO',
          data: chartRows.map(
            (row) => row.aprovado
          ),
          borderColor: UI.colors.success,
          backgroundColor: approvedGradient,
          borderWidth: width <= 700 ? 2 : 3,
          fill: true,
          tension: 0.28,
          pointRadius:
            responsive.pointRadius,
          pointHoverRadius:
            responsive.hoverRadius,
          pointHitRadius: 12,
          pointBackgroundColor:
            UI.colors.success,
          pointBorderColor: '#ffffff',
          pointBorderWidth: 1,
          yAxisID: 'quantity',
        },
        {
          label: 'NG VISÃO',
          data: chartRows.map(
            (row) => row.reprovado
          ),
          borderColor: UI.colors.danger,
          backgroundColor: 'transparent',
          borderWidth: 2,
          borderDash: [7, 4],
          fill: false,
          tension: 0.26,
          pointRadius:
            responsive.pointRadius,
          pointHoverRadius:
            responsive.hoverRadius,
          pointHitRadius: 12,
          pointBackgroundColor:
            UI.colors.danger,
          pointBorderColor: '#ffffff',
          pointBorderWidth: 1,
          yAxisID: 'quantity',
        },
        {
          label: 'EFICIÊNCIA VISÃO',
          data: chartRows.map(
            (row) => row.eficiencia
          ),
          borderColor: UI.colors.warning,
          backgroundColor: 'transparent',
          borderWidth: 2,
          fill: false,
          tension: 0.22,
          pointRadius: Math.max(
            2,
            responsive.pointRadius - 1
          ),
          pointHoverRadius:
            responsive.hoverRadius,
          pointHitRadius: 12,
          pointBackgroundColor:
            UI.colors.warning,
          pointBorderColor: '#ffffff',
          pointBorderWidth: 1,
          yAxisID: 'efficiency',
        },
      ],
    }

    const options = {
      responsive: true,
      maintainAspectRatio: false,
      resizeDelay: 120,

      normalized: true,

      animation: {
        duration: 220,
      },

      interaction: {
        intersect: false,
        mode: 'index',
      },

      layout: {
        padding: {
          top: 0,
          right: width <= 520 ? 2 : 5,
          bottom: 0,
          left: width <= 520 ? 2 : 5,
        },
      },

      plugins: {
        legend: {
          display: true,
          position:
            responsive.legendPosition,
          align:
            responsive.legendAlign,

          labels: {
            color: UI.colors.muted,

            font: {
              family: MONO_FONT,
              size:
                responsive.legendFontSize,
              weight: '700',
            },

            boxWidth: 10,
            boxHeight: 7,
            usePointStyle: true,
            pointStyle: 'circle',
            padding:
              responsive.legendPadding,
          },
        },

        tooltip: {
          backgroundColor:
            UI.colors.tooltip,

          titleColor: '#f8fafc',
          bodyColor: '#e2e8f0',
          footerColor: '#cbd5e1',

          borderColor:
            'rgba(148, 163, 184, 0.20)',

          borderWidth: 1,

          displayColors: true,

          padding:
            responsive.tooltipPadding,

          titleFont: {
            family: MONO_FONT,
            size:
              responsive.tooltipTitleSize,
            weight: '700',
          },

          bodyFont: {
            family: MONO_FONT,
            size:
              responsive.tooltipBodySize,
          },

          footerFont: {
            family: MONO_FONT,
            size:
              responsive.tooltipBodySize,
            weight: '700',
          },

          callbacks: {
            title: (items) => (
              items.length
                ? `HORÁRIO: ${items[0].label}`
                : ''
            ),

            label: (item) => {
              const datasetLabel =
                item.dataset.label || ''

              const value =
                safeNumber(item.raw)

              if (
                datasetLabel.includes(
                  'EFICIÊNCIA'
                )
              ) {
                return (
                  `${datasetLabel}: ` +
                  `${value.toFixed(1)}%`
                )
              }

              return (
                `${datasetLabel}: ` +
                value.toLocaleString('pt-BR')
              )
            },

            footer: (items) => {
              if (!items.length) {
                return ''
              }

              const rawIndex =
                items[0].dataIndex

              const realIndex = Math.min(
                rawIndex,
                rows.length - 1
              )

              const row = rows[realIndex]

              if (!row) {
                return ''
              }

              return (
                'TOTAL TESTADOS: ' +
                row.total.toLocaleString(
                  'pt-BR'
                )
              )
            },
          },
        },
      },

      scales: {
        x: {
          offset: rows.length === 1,

          grid: {
            display: false,
          },

          border: {
            color: UI.colors.axis,
          },

          ticks: {
            color: UI.colors.muted,
            autoSkip: true,

            maxTicksLimit:
              responsive.maxTicksLimit,

            maxRotation:
              responsive.maxRotation,

            minRotation: 0,

            font: {
              family: MONO_FONT,
              size:
                responsive.tickFontSize,
            },

            callback(value, index) {
              if (
                chartRows[index]?.synthetic
              ) {
                return ''
              }

              return this.getLabelForValue(
                value
              )
            },
          },
        },

        quantity: {
          beginAtZero: true,
          position: 'left',
          suggestedMax: 5,

          grid: {
            color: UI.colors.grid,
          },

          border: {
            color: UI.colors.axis,
          },

          ticks: {
            color: UI.colors.muted,
            precision: 0,
            stepSize: 1,

            font: {
              family: MONO_FONT,
              size:
                responsive.tickFontSize,
            },
          },

          title: {
            display:
              responsive.showAxisTitles,

            text: 'Quantidade de peças',
            color: UI.colors.muted,

            font: {
              family: MONO_FONT,
              size:
                responsive.tickFontSize,
              weight: '700',
            },
          },
        },

        efficiency: {
          beginAtZero: true,
          max: 100,
          position: 'right',

          grid: {
            drawOnChartArea: false,
          },

          border: {
            color: UI.colors.axis,
          },

          ticks: {
            color: UI.colors.warning,
            stepSize: 20,

            callback: (value) =>
              `${value}%`,

            font: {
              family: MONO_FONT,
              size:
                responsive.tickFontSize,
            },
          },

          title: {
            display:
              responsive.showAxisTitles,

            text: 'Eficiência visual',
            color: UI.colors.warning,

            font: {
              family: MONO_FONT,
              size:
                responsive.tickFontSize,
              weight: '700',
            },
          },
        },
      },
    }

    if (chartRef.current) {
      chartRef.current.data = chartData
      chartRef.current.options = options
      chartRef.current.update('none')

      return undefined
    }

    chartRef.current = new Chart(
      context,
      {
        type: 'line',
        data: chartData,
        options,
      }
    )

    return undefined
  }, [height, rows])

  useEffect(() => {
    const container =
      containerRef.current

    if (
      !container ||
      typeof ResizeObserver === 'undefined'
    ) {
      return undefined
    }

    resizeObserverRef.current =
      new ResizeObserver(() => {
        if (resizeFrameRef.current) {
          window.cancelAnimationFrame(
            resizeFrameRef.current
          )
        }

        resizeFrameRef.current =
          window.requestAnimationFrame(
            () => {
              if (chartRef.current) {
                chartRef.current.resize()
              }
            }
          )
      })

    resizeObserverRef.current.observe(
      container
    )

    return () => {
      if (resizeObserverRef.current) {
        resizeObserverRef.current.disconnect()
        resizeObserverRef.current = null
      }

      if (resizeFrameRef.current) {
        window.cancelAnimationFrame(
          resizeFrameRef.current
        )

        resizeFrameRef.current = null
      }
    }
  }, [])

  useEffect(() => {
    return () => {
      if (chartRef.current) {
        chartRef.current.destroy()
        chartRef.current = null
      }
    }
  }, [])

  const customHeight =
    Number.isFinite(Number(height)) &&
    Number(height) > 0
      ? `${Number(height)}px`
      : undefined

  if (rows.length === 0) {
    return (
      <div
        className="hourly-chart-empty"
        style={
          customHeight
            ? { minHeight: customHeight }
            : undefined
        }
        role="status"
        aria-live="polite"
      >
        <strong>
          Nenhuma produção registrada
        </strong>

        <span>
          O gráfico será preenchido quando
          novas inspeções forem recebidas.
        </span>
      </div>
    )
  }

  return (
    <div
      ref={containerRef}
      className="hourly-chart-container"
      style={
        customHeight
          ? { height: customHeight }
          : undefined
      }
    >
      <canvas
        id="hourlyChart"
        ref={canvasRef}
        aria-label="Gráfico de produtividade horária da inspeção visual"
        role="img"
      />
    </div>
  )
}