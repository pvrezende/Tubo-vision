import React, {
  useEffect,
  useMemo,
  useState,
} from 'react'

const DEFAULT_SHIFTS = {
  shift1: '06:00-14:00',
  shift2: '14:00-22:00',
  shift3: '22:00-06:00',
}

const CAPILAR_MODELS = [
  {
    id: '2505',
    document: '2,80 2505 - 1 900 90.pdf',
    application:
      'Unidade Externa HW ECO INVERTER III 18K',
    drawingNumber: 'ARC 1 900 90 2505 00',
    externalDiameter: '2,80 mm',
    internalDiameter: '1,40 mm',
    developedLength: '600 mm',
    flowAfterForming: '2,2 ±0,1 CFM',
    numberOfTurns: '3,0 voltas',
  },
  {
    id: '2508',
    document: '2,95 2508 - 1 900 90.pdf',
    application:
      'Unidade Externa HW ECO INVERTER III 30K FRIO',
    drawingNumber: 'ARC 1 900 90 2508 00',
    externalDiameter: '2,95 mm',
    internalDiameter: '1,62 mm',
    developedLength: '309,2 mm',
    flowAfterForming: '3,5 ±0,1 CFM',
    numberOfTurns: '1,25 voltas',
  },
  {
    id: '2507',
    document: '2,80 2507 - 1 900 90.pdf',
    application:
      'Unidade Externa HW ECO INVERTER III 30K',
    drawingNumber: 'ARC 1 900 90 2507 00',
    externalDiameter: '2,80 mm',
    internalDiameter: '1,65 mm',
    developedLength: '490 mm',
    flowAfterForming: '4,1 ±0,1 CFM',
    numberOfTurns: '2,25 voltas',
  },
  {
    id: '2511',
    document: '2,70 2511 - 1 900 90.pdf',
    application:
      'AUX HIGHWALL 09K UNIDADE EXTERNA',
    drawingNumber: 'Arquivo 2511',
    externalDiameter: '2,70 mm',
    internalDiameter: '1,11 mm',
    developedLength: '363,3 mm',
    flowAfterForming: '1,5 ±0,1 CFM',
    numberOfTurns: '2,25 voltas',
  },
  {
    id: '2514',
    document: '2,95 2514 - 1 900 90.PDF',
    application:
      'Conjunto GMCC COMP. KTN150D43UFZC31 para ECO INVERTER III 24.000 BTU/H Q/F',
    drawingNumber: 'ARC 1 900 90 2514 00',
    externalDiameter: '2,95 mm',
    internalDiameter: '1,62 mm',
    developedLength: '489,7 mm',
    flowAfterForming: '3,5 ±0,1 CFM',
    numberOfTurns: '1,5 voltas',
  },
  {
    id: '2513',
    document: '2,95 2513 - 1 900 90.PDF',
    application:
      'ODU ECO INVERTER III 24K BTU/H FRIO (Compressor GMCC KSN140D53SFZM3)',
    drawingNumber: 'ARC 1 900 99 2513 00',
    externalDiameter: '2,95 mm',
    internalDiameter: '1,62 mm',
    developedLength: '628,8 mm',
    flowAfterForming: '3,1 ±0,1 CFM',
    numberOfTurns: '2 voltas',
  },
  {
    id: '2512',
    document: '2,70 2512 - 1 900 90.pdf',
    application:
      'Unidade Externa ECO INVERTER III 12K BTU/H FRIO (Compressor GMCC KSN89D28UE4A31)',
    drawingNumber: 'ARC 1 900 99 2512 00',
    externalDiameter: '2,70 mm',
    internalDiameter: '1,30 mm',
    developedLength: '944,2 mm',
    flowAfterForming: '1,5 ±0,1 CFM',
    numberOfTurns: '4,25 voltas',
  },
]

function loadStoredShifts() {
  try {
    const stored =
      window.localStorage.getItem('shiftConfig')

    if (!stored) {
      return DEFAULT_SHIFTS
    }

    const parsed = JSON.parse(stored)

    return {
      shift1:
        parsed?.shift1 ||
        DEFAULT_SHIFTS.shift1,

      shift2:
        parsed?.shift2 ||
        DEFAULT_SHIFTS.shift2,

      shift3:
        parsed?.shift3 ||
        DEFAULT_SHIFTS.shift3,
    }
  } catch (error) {
    console.error(
      'Erro ao carregar configuração de turnos:',
      error
    )

    return DEFAULT_SHIFTS
  }
}

function isValidTime(value) {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(
    String(value || '').trim()
  )
}

function isValidShiftInterval(value) {
  const [start, end, ...rest] =
    String(value || '')
      .trim()
      .split('-')

  return (
    rest.length === 0 &&
    isValidTime(start) &&
    isValidTime(end) &&
    start !== end
  )
}

function SettingsSectionHeader({
  title,
  description,
}) {
  return (
    <header className="settings-section-header">
      <h2>{title}</h2>

      <p>{description}</p>
    </header>
  )
}

function ShiftInput({
  id,
  label,
  value,
  placeholder,
  invalid,
  onChange,
}) {
  return (
    <div className="settings-input-group">
      <label htmlFor={id}>
        {label}
      </label>

      <input
        id={id}
        name={id}
        type="text"
        value={value}
        placeholder={placeholder}
        inputMode="numeric"
        autoComplete="off"
        spellCheck={false}
        className={invalid ? 'invalid' : ''}
        aria-invalid={invalid}
        aria-describedby={`${id}-hint`}
        onChange={onChange}
      />

      <span
        id={`${id}-hint`}
        className={
          invalid
            ? 'settings-input-hint error'
            : 'settings-input-hint'
        }
      >
        {invalid
          ? 'Informe no formato HH:MM-HH:MM.'
          : 'Formato esperado: HH:MM-HH:MM'}
      </span>
    </div>
  )
}

function CapilarModelCard({ model }) {
  return (
    <article className="capilar-model-card">
      <header className="capilar-card-header">
        <div>
          <span className="capilar-card-eyebrow">
            MODELO
          </span>

          <h3>{model.id}</h3>
        </div>

        <span
          className="capilar-document-badge"
          title={model.document}
        >
          {model.document}
        </span>
      </header>

      <div className="capilar-card-description">
        <p>
          <strong>Aplicação:</strong>
          <span>{model.application}</span>
        </p>

        <p>
          <strong>Nº do desenho:</strong>
          <span>{model.drawingNumber}</span>
        </p>
      </div>

      <div className="capilar-specification-grid">
        <div className="capilar-specification-group">
          <h4>Dimensões</h4>

          <dl>
            <div>
              <dt>Ø externo</dt>
              <dd>{model.externalDiameter}</dd>
            </div>

            <div>
              <dt>Ø interno</dt>
              <dd>{model.internalDiameter}</dd>
            </div>
          </dl>
        </div>

        <div className="capilar-specification-group">
          <h4>Especificações</h4>

          <dl>
            <div>
              <dt>Comprimento</dt>
              <dd>{model.developedLength}</dd>
            </div>

            <div>
              <dt>Voltas</dt>
              <dd>{model.numberOfTurns}</dd>
            </div>
          </dl>
        </div>

        <div className="capilar-specification-group">
          <h4>Performance</h4>

          <dl>
            <div>
              <dt>Vazão após formação</dt>
              <dd>{model.flowAfterForming}</dd>
            </div>
          </dl>
        </div>
      </div>
    </article>
  )
}

export default function SettingsPage({
  goBack,
}) {
  const [activeSection, setActiveSection] =
    useState('shifts')

  const [shifts, setShifts] =
    useState(() => loadStoredShifts())

  const [saveStatus, setSaveStatus] =
    useState('')

  const invalidShifts = useMemo(
    () => ({
      shift1:
        !isValidShiftInterval(
          shifts.shift1
        ),

      shift2:
        !isValidShiftInterval(
          shifts.shift2
        ),

      shift3:
        !isValidShiftInterval(
          shifts.shift3
        ),
    }),
    [shifts]
  )

  const hasInvalidShift =
    Object.values(invalidShifts)
      .some(Boolean)

  useEffect(() => {
    if (!saveStatus) {
      return undefined
    }

    const timer =
      window.setTimeout(
        () => setSaveStatus(''),
        3500
      )

    return () => {
      window.clearTimeout(timer)
    }
  }, [saveStatus])

  function handleChange(event) {
    const { name, value } =
      event.target

    setShifts((previous) => ({
      ...previous,
      [name]: value,
    }))

    setSaveStatus('')
  }

  function saveShifts(event) {
    event.preventDefault()

    if (hasInvalidShift) {
      setSaveStatus(
        'Corrija os horários antes de salvar.'
      )

      return
    }

    try {
      window.localStorage.setItem(
        'shiftConfig',
        JSON.stringify(shifts)
      )

      window.dispatchEvent(
        new CustomEvent(
          'tubovision:shift-config-updated',
          {
            detail: shifts,
          }
        )
      )

      setSaveStatus(
        'Configurações salvas com sucesso.'
      )
    } catch (error) {
      console.error(
        'Erro ao salvar configuração de turnos:',
        error
      )

      setSaveStatus(
        'Não foi possível salvar as configurações.'
      )
    }
  }

  function restoreDefaultShifts() {
    setShifts(DEFAULT_SHIFTS)
    setSaveStatus(
      'Horários padrão restaurados. Clique em salvar para confirmar.'
    )
  }

  function renderShiftsSection() {
    return (
      <section
        className="settings-section"
        aria-labelledby="settings-shifts-title"
      >
        <SettingsSectionHeader
          title="Configuração de turnos"
          description="Defina os horários padrão de operação utilizados pela dashboard."
        />

        <form
          className="settings-shifts-form"
          onSubmit={saveShifts}
          noValidate
        >
          <div className="settings-shifts-grid">
            <ShiftInput
              id="shift1"
              label="Turno 1 — Manhã"
              value={shifts.shift1}
              placeholder="06:00-14:00"
              invalid={invalidShifts.shift1}
              onChange={handleChange}
            />

            <ShiftInput
              id="shift2"
              label="Turno 2 — Tarde"
              value={shifts.shift2}
              placeholder="14:00-22:00"
              invalid={invalidShifts.shift2}
              onChange={handleChange}
            />

            <ShiftInput
              id="shift3"
              label="Turno 3 — Noite"
              value={shifts.shift3}
              placeholder="22:00-06:00"
              invalid={invalidShifts.shift3}
              onChange={handleChange}
            />
          </div>

          <div className="settings-form-actions">
            <button
              type="submit"
              className="btn-glow settings-save-button"
              disabled={hasInvalidShift}
            >
              Salvar configurações
            </button>

            <button
              type="button"
              className="settings-secondary-button"
              onClick={restoreDefaultShifts}
            >
              Restaurar padrão
            </button>
          </div>

          {saveStatus && (
            <div
              className={`settings-save-status ${
                hasInvalidShift
                  ? 'error'
                  : 'success'
              }`}
              role="status"
              aria-live="polite"
            >
              {saveStatus}
            </div>
          )}
        </form>
      </section>
    )
  }

  function renderCapilarSection() {
    return (
      <section
        className="settings-section"
        aria-labelledby="settings-capilar-title"
      >
        <SettingsSectionHeader
          title="Especificações técnicas dos capilares"
          description="ELGIN INDUSTRIAL DA AMAZÔNIA LTDA — Tubos de cobre NC12200."
        />

        <div className="capilar-common-characteristics">
          <h3>
            Características comuns
          </h3>

          <ul>
            <li>
              Material: Tubo de cobre NC12200
            </li>

            <li>
              Pressão hidrostática mínima:
              1500 PSIG
            </li>

            <li>
              Tratamento térmico:
              recozido leve
            </li>
          </ul>
        </div>

        <div className="capilar-models-grid">
          {CAPILAR_MODELS.map((model) => (
            <CapilarModelCard
              key={model.id}
              model={model}
            />
          ))}
        </div>
      </section>
    )
  }

  return (
    <div className="settings-page">
      <aside className="settings-sidebar">
        <div className="settings-sidebar-header">
          <span className="settings-eyebrow">
            TUBOVISION
          </span>

          <h1>Configurações</h1>

          <p>
            Painel de controle do sistema
          </p>
        </div>

        <nav
          className="settings-navigation"
          aria-label="Seções das configurações"
        >
          <button
            type="button"
            className={
              activeSection === 'shifts'
                ? 'active'
                : ''
            }
            aria-current={
              activeSection === 'shifts'
                ? 'page'
                : undefined
            }
            onClick={() => (
              setActiveSection('shifts')
            )}
          >
            Configurações de turno
          </button>

          <button
            type="button"
            className={
              activeSection === 'capilar'
                ? 'active'
                : ''
            }
            aria-current={
              activeSection === 'capilar'
                ? 'page'
                : undefined
            }
            onClick={() => (
              setActiveSection('capilar')
            )}
          >
            Especificações dos capilares
          </button>
        </nav>

        <div className="settings-sidebar-footer">
          <button
            type="button"
            className="settings-back-button"
            onClick={goBack}
          >
            <span aria-hidden="true">
              ←
            </span>

            Voltar ao dashboard
          </button>
        </div>
      </aside>

      <main className="settings-main-content">
        <div className="settings-content-container">
          {activeSection === 'shifts'
            ? renderShiftsSection()
            : renderCapilarSection()}
        </div>
      </main>
    </div>
  )
}