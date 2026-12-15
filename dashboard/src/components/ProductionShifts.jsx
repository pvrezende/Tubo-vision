import React, {useEffect, useState} from 'react'
import {getProductionShifts} from '../api'

export default function ProductionShifts() {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let mounted = true
    const refresh = async () => {
      try {
        const value = await getProductionShifts()
        if (mounted) {setData(value); setFailed(false)}
      } catch { if (mounted) setFailed(true) }
    }
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => {mounted = false; clearInterval(timer)}
  }, [])
  return <div style={{padding: '6px 12px', background: '#fff', border: '1px solid #cbd5e1', fontSize: 12}}>
    <strong>Expediente Elgin · Manaus</strong>
    {failed ? <div>Configuração de turnos indisponível; não foi possível confirmar o estado atual.</div> : data ?
      <div style={{display: 'flex', gap: 16, flexWrap: 'wrap'}}>{Object.entries(data.shifts).map(([id, shift]) => <div key={id} style={{flex: '1 1 230px', minWidth: 0, color: shift.enabled || (id === data.current && data.extra_active) ? '#166534' : '#b91c1c'}}>
        <strong>{id === data.current ? '▶ ' : ''}Turno {id} · {shift.start}–{shift.end}</strong>
        <div title={shift.reason} style={{overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>{id === data.current && data.active_work?.length ? data.active_work.map(e => `Expediente operador T${e.shift} até ${e.end}`).join(' · ') : id === data.current && data.extra_active ? (data.active_extras || []).map(e => `Extra T${e.shift}: ${e.start}–${e.end}`).join(' · ') : shift.enabled ? 'Habilitado' : `BLOQUEADO — ${shift.reason}`}</div>
      </div>)}</div> : <div>Consultando turnos…</div>}
    {!failed && data?.extra?.enabled && !data.extra_active && <div>Extra autorizado: {data.extra.date} · 15:20–17:00 (fora da janela agora)</div>}
    {!failed && data?.extra?.version === 2 && <div>Extras semanais configurados · exceções por data no aplicativo Python</div>}
  </div>
}
