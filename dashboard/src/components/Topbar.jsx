import React from 'react'

export default function Topbar({
  date,
  setDate,
  turno,
  setTurno,
  onRefresh,
  autoTurno,
  modelOptions = [],
  selectedModel = '',
  setSelectedModel = () => {},
  onResetDay = () => {},
  resetActive = false,
}) {
  const turnoValue = autoTurno ? 'AUTO' : String(turno || '1')

  return (
    <header className="topbar">
      <div className="brand">
        <div className="logo-dot" aria-hidden="true" />

        <div className="title">
          <h1>
            Inspeção Capilar
            {' '}
            <span className="version">v2.5</span>
          </h1>

          <p className="sub">
            Monitoramento de Produção em Tempo Real
          </p>
        </div>
      </div>

      <div
        className="filters dashboard-filters"
        role="group"
        aria-label="Filtros da dashboard"
      >
        <div className="input-group">
          <label htmlFor="date">DATA</label>

          <input
            id="date"
            type="date"
            value={date || ''}
            onChange={(event) => setDate(event.target.value)}
            aria-label="Filtrar dashboard por data"
          />
        </div>

        <div className="input-group">
          <label htmlFor="turno">TURNO</label>

          <select
            id="turno"
            value={turnoValue}
            onChange={(event) => setTurno(event.target.value)}
            title={
              autoTurno
                ? `Turno automático atual: ${turno || '-'}`
                : `Turno manual selecionado: ${turno || '-'}`
            }
            aria-label="Filtrar dashboard por turno"
          >
            <option value="AUTO">Todos os turnos</option>
            <option value="1">1º · 07:00–15:20</option>
            <option value="2">2º · 15:20–23:27</option>
            <option value="3">3º · 23:27–07:00</option>
          </select>
        </div>

        <div className="input-group model-filter-group">
          <label htmlFor="modelo">MODELO</label>

          <select
            id="modelo"
            value={selectedModel || ''}
            onChange={(event) => setSelectedModel(event.target.value)}
            aria-label="Filtrar dashboard por modelo"
          >
            <option value="">Todos os modelos</option>

            {modelOptions.map((model) => {
              const value = String(model || '').trim()

              if (!value) {
                return null
              }

              return (
                <option
                  key={value}
                  value={value}
                >
                  {value}
                </option>
              )
            })}
          </select>
        </div>

        <button
          id="refresh"
          type="button"
          className="btn-glow"
          onClick={onRefresh}
          title="Atualizar os dados da dashboard"
          aria-label="Sincronizar dados da dashboard"
        >
          SINCRONIZAR
        </button>

        <button
          type="button"
          className={`btn-reset-day ${resetActive ? 'active' : ''}`}
          onClick={onResetDay}
          title={
            resetActive
              ? 'O reset visual está ativo para os filtros selecionados'
              : 'Resetar visualmente os dados da data, turno e modelo selecionados'
          }
          aria-pressed={resetActive}
          aria-label={
            resetActive
              ? 'Reset visual ativo'
              : 'Resetar dados visuais do período'
          }
        >
          {resetActive ? 'RESET ATIVO' : 'RESETAR DIA'}
        </button>
      </div>
    </header>
  )
}