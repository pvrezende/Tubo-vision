import React, {useEffect, useState} from 'react'
import {getSideSummary} from '../api'

export default function SideComparison({date, turno, model, runtimeLines = []}) {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    let alive = true
    let busy = false
    setRows(null)
    const refresh = async () => {
      if (busy) return
      busy = true
      try {
        const data = await Promise.all(['A','B'].map(async side => ({side, ...await getSideSummary({date, turno, model, side})})))
        if (alive) {setRows(data); setError(false)}
      } catch { if (alive) setError(true) }
      finally {busy = false}
    }
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => {alive = false; clearInterval(timer)}
  }, [date, turno, model])
  const rate = row => Number(row.total) > 0 ? Number(row.reprovado) / Number(row.total) * 100 : null
  const comparable = rows && rows.every(row => Number(row.total) > 0)
  let comparison = 'Sem testes suficientes nos dois lados para comparar.'
  if (comparable) {
    const difference = rate(rows[0]) - rate(rows[1])
    comparison = Math.abs(difference) < 0.000001 ? 'Os dois lados têm a mesma taxa de reprovação.' :
      `Maior taxa de reprovação: lado ${difference > 0 ? 'A' : 'B'} (${Math.abs(difference).toFixed(2)} pontos percentuais de diferença).`
  }
  return <section className="operational-console">
    <span className="operational-eyebrow">CONSOLE OPERACIONAL · COMPARAÇÃO DOS LADOS</span>
    {error ? <div role="status">Não foi possível atualizar a comparação. Aguarde a próxima consulta.</div> : !rows ? <div>Consultando A e B…</div> : <>
      <div style={{display:'flex', gap:12, flexWrap:'wrap'}}>
        {rows.map(row => {
          const line = runtimeLines.find(line => String(line.side).toUpperCase() === row.side) || {}
          const total = Number(row.total || 0)
          return <div key={row.side} style={{flex:'1 1 320px', background:'#f8fafc', border:'1px solid #dbe3ef', borderRadius:6, padding:8}}>
            <strong>Lado {row.side} · {line.line_name || `Linha ${row.side === 'A' ? '1' : '2'}`}</strong>
            <div style={{fontSize:12}}>Linha: {line.status || 'Sem informação'} · Câmera: {line.camera_status || 'Sem informação'} · Modelo: {line.active_model || '—'}</div>
            <div style={{display:'flex', gap:16, marginTop:6, flexWrap:'wrap'}}>
              <span>Total: <strong>{total.toLocaleString('pt-BR')}</strong></span>
              <span style={{color:'#047857'}}>Aprovados: <strong>{Number(row.aprovado || 0).toLocaleString('pt-BR')}</strong> ({total ? (Number(row.aprovado)/total*100).toFixed(2)+'%' : '—'})</span>
              <span style={{color:'#b91c1c'}}>Reprovados: <strong>{Number(row.reprovado || 0).toLocaleString('pt-BR')}</strong> ({total ? rate(row).toFixed(2)+'%' : '—'})</span>
            </div>
          </div>
        })}
      </div>
      <div style={{fontSize:12, marginTop:6}}>{comparison}</div>
    </>}
  </section>
}
