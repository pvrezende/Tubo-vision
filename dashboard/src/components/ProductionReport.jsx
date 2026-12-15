import React, {useState} from 'react'
import {getProductionReport} from '../api'

const labels = {EM_PRODUCAO:'Em produção', MAQUINA_PARADA:'Parada', EM_MANUTENCAO:'Manutenção', MAQUINA_DESLIGADA:'Desligada', ESTADO_ELETRICO_INCONSISTENTE:'Sinal inconsistente'}
const number = value => value == null ? '—' : Number(value).toLocaleString('pt-BR',{maximumFractionDigits:2})
const pct = value => value == null ? '—' : `${number(value)}%`
const dateLabel = value => value.split('-').reverse().join('/')
const stamp = value => `${dateLabel(value.slice(0,10))} ${value.slice(11,19)}`
const duration = value => {const s=Math.floor(value||0); return `${Math.floor(s/3600)}h ${String(Math.floor(s%3600/60)).padStart(2,'0')}min ${String(s%60).padStart(2,'0')}s`}

export default function ProductionReport({date}) {
  const [start,setStart] = useState(date)
  const [end,setEnd] = useState(date)
  const [turno,setTurno] = useState('todos')
  const [side,setSide] = useState('todos')
  const [report,setReport] = useState(null)
  const [loading,setLoading] = useState(false)
  const [error,setError] = useState('')
  const stale = report && (report.start !== start || report.requested_end !== end || report.shift !== turno)
  async function generate(event) {
    event.preventDefault(); setLoading(true); setError(''); setReport(null)
    try {setReport(await getProductionReport({start,end,turno}))}
    catch(err) {setError(`Não foi possível gerar o relatório: ${err.message}`)}
    finally {setLoading(false)}
  }
  return <section className="production-report">
    <div className="report-controls">
      <h2>Relatório OEE e produção real</h2>
      <p>Consulte o histórico completo por período. A e B são analisados separadamente, sem somar peças dos dois lados.</p>
      <form onSubmit={generate} className="report-filters">
        <label>Data inicial<input required type="date" value={start} onChange={e=>setStart(e.target.value)}/></label>
        <label>Data final<input required type="date" min={start} value={end} onChange={e=>setEnd(e.target.value)}/></label>
        <label>Turno<select value={turno} onChange={e=>setTurno(e.target.value)}><option value="todos">Todos os turnos</option><option value="1">1 · 07:00–15:20</option><option value="2">2 · 15:20–23:27</option><option value="3">3 · 23:27–07:00</option></select></label>
        <label>Lado<select value={side} onChange={e=>setSide(e.target.value)}><option value="todos">A e B separados</option><option>A</option><option>B</option></select></label>
        <button className="btn-glow" disabled={loading}>{loading?'Gerando…':'Gerar relatório'}</button>
        <button type="button" className="btn-reset-day" disabled={!report || stale || loading} onClick={()=>window.print()}>Imprimir / PDF</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {stale && <p role="status">Filtros alterados. Gere novamente para atualizar o relatório.</p>}
    </div>
    {report && !stale && <div className="report-document">
      <header><span>TUBOVISION · ELGIN</span><h2>Relatório de produção e indicadores OEE</h2>
        <p>{dateLabel(report.start)} a {dateLabel(report.requested_end)} · {report.shift==='todos'?'Todos os turnos':`Turno ${report.shift}`} · Horário de Manaus</p>
        <p>Emitido em {stamp(report.generated_at)} · Dados até {stamp(report.end_exclusive)} · Engenharia: revisão {report.engineering_revision ?? '—'}</p>
      </header>
      <p className="report-note">Cada peça passa uma única vez. Reenvios do mesmo ID não geram outra peça. Os lados são contabilizados separadamente. OEE usa somente os intervalos planejados na Engenharia; períodos sem plano permanecem no histórico geral. Qualidade refere-se à inspeção visual.</p>
      {report.sides.filter(r=>side==='todos'||r.side===side).map(r=><article className="report-side" key={r.side}>
        <h2>Lado {r.side}</h2>
        <div className="report-metrics">
          {[['Peças no período',number(r.total)],['Aprovadas',number(r.approved)],['Reprovadas',number(r.rejected)],['Qualidade visual geral',pct(r.quality_pct)],['Reprovação',r.total?pct(r.rejected/r.total*100):'—'],['Peças/h em produção',number(r.tests_per_running_hour)],['Tempo em produção / registrado',pct(r.running_share_pct)]].map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}
        </div>
        {r.engineering && <>
          <h3>OEE · intervalos planejados</h3>
          <div className="report-metrics">{[['Disponibilidade',pct(r.engineering.availability_pct)],['Performance',pct(r.engineering.performance_pct)],['Qualidade (OEE)',pct(r.engineering.quality_pct)],['OEE',pct(r.engineering.oee_pct)],['Tempo planejado consultado',duration(r.engineering.planned_seconds)],['Em operação no plano',duration(r.engineering.running_seconds)],['Total produzido no período planejado',number(r.engineering.planned_pieces)],['Fora do plano',number(r.engineering.outside_plan_pieces)],['Meta integral dos planos',number(r.engineering.target)],['Atingimento da meta',r.engineering.partial?'Consulta parcial':pct(r.engineering.target_attainment_pct)]].map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
          {r.engineering.reasons.map(reason=><p className="report-note" key={reason}>{reason}</p>)}
          {r.engineering.partial&&<p className="report-note">Consulta parcial de planejamento: os tempos e fatores consideram somente a parte consultada e já decorrida. A meta integral não foi rateada automaticamente.</p>}
          <div className="report-table-wrap"><table><thead><tr><th>Plano / revisão</th><th>Modelo</th><th>Início → fim</th><th>Ciclo ideal</th><th>Meta integral</th><th>Peças consultadas</th></tr></thead><tbody>{r.engineering.plans.map(p=><tr key={p.id}><td>{p.id} / {p.revision}</td><td>{p.model}</td><td>{stamp(p.start)} → {stamp(p.end)}</td><td>{number(p.cycle_seconds)} s</td><td>{number(p.target)}</td><td>{number(p.produced)}</td></tr>)}</tbody></table></div>
          <p className="report-note">Disponibilidade = operação ÷ planejado. Performance = soma dos tempos ideais das peças ÷ operação. Qualidade (%) = peças aprovadas ÷ total de peças produzidas (aprovadas + reprovadas) × 100. Para o OEE, são consideradas as peças produzidas nos intervalos planejados do lado consultado; a meta de produção não entra no cálculo da Qualidade. OEE = produto dos três fatores. “—” indica cálculo indisponível, não zero. Valores acima de 100% exigem revisão das referências.</p>
        </>}
        <p className="report-note">Produtividade: {number(r.running_tests)} testes realizados durante intervalos registrados como “Em produção”, divididos pelas horas desses intervalos. Não representa comparação com uma meta.</p>
        <h3>Distribuição do tempo</h3>
        <div className="report-table-wrap"><table><thead><tr><th>Estado</th><th>Duração</th></tr></thead><tbody>
          {Object.entries(r.states).map(([state,seconds])=><tr key={state}><td>{labels[state]}</td><td>{duration(seconds)}</td></tr>)}
          <tr><td>Sem registro (causa não identificada)</td><td>{duration(r.unrecorded_seconds)}</td></tr>
          <tr><th>Período consultado decorrido</th><th>{duration(r.selected_seconds)}</th></tr>
        </tbody></table></div>
        {r.overlap_seconds>0 && <p className="report-note">Há {duration(r.overlap_seconds)} de registros sobrepostos. Foi considerado o estado iniciado mais recentemente, sem duplicar tempo. Revisar a origem dos registros.</p>}
        <h3>Produção por dia</h3>
        <div className="report-table-wrap"><table><thead><tr><th>Data</th><th>Testes</th><th>OK</th><th>NG</th><th>Qualidade</th><th>Produção</th><th>Parada</th></tr></thead><tbody>
          {r.daily.map(d=><tr key={d.date}><td>{dateLabel(d.date)}</td><td>{number(d.total)}</td><td>{number(d.approved)}</td><td>{number(d.rejected)}</td><td>{d.total?pct(d.approved/d.total*100):'—'}</td><td>{duration(d.running_seconds)}</td><td>{duration(d.stopped_seconds)}</td></tr>)}
          {!r.daily.length && <tr><td colSpan="7">Sem registros neste período.</td></tr>}
        </tbody></table></div>
        <h3>Testes por modelo</h3>
        <div className="report-table-wrap"><table><thead><tr><th>Modelo</th><th>Testes</th><th>OK</th><th>NG</th><th>Qualidade</th></tr></thead><tbody>
          {r.models.map(m=><tr key={m.model}><td>{m.model}</td><td>{number(m.total)}</td><td>{number(m.approved)}</td><td>{number(m.rejected)}</td><td>{pct(m.approved/m.total*100)}</td></tr>)}
          {!r.models.length && <tr><td colSpan="5">Sem testes neste período.</td></tr>}
        </tbody></table></div>
        <h3>Histórico de paradas e outros estados</h3>
        <div className="report-table-wrap"><table><thead><tr><th>Início</th><th>Fim</th><th>Estado</th><th>Duração</th><th>Motivo / observação</th></tr></thead><tbody>
          {r.history.map((h,i)=><tr key={i}><td>{stamp(h.start)}</td><td>{stamp(h.end)}</td><td>{labels[h.state]}</td><td>{duration(h.seconds)}</td><td>{h.reason}{h.detail && ` — ${h.detail}`}</td></tr>)}
          {!r.history.length && <tr><td colSpan="5">Nenhum intervalo registrado para exibir.</td></tr>}
        </tbody></table></div>
      </article>)}
      <footer className="report-note">Datas civis inclusivas; turno 3 considera 00:00–07:00 e 23:27–24:00 de cada data selecionada. Tempos são recortados no período e no momento da emissão. Ausência de registro não comprova parada ou falha de comunicação. Estados refletem os sinais recebidos pelo sistema. Alterações atuais de expediente não reconstituem o planejamento histórico. Relatório não afetado pelo reset visual da dashboard.</footer>
    </div>}
  </section>
}
