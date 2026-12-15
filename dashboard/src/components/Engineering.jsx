import React,{useEffect,useRef,useState} from 'react'
import {getEngineering,getEngineeringHistory,saveEngineering} from '../api'

const sections=[['plan','Planejamentos'],['model','Ciclos dos modelos'],['history','Histórico']]
const formatDate=value=>{if(!value)return '—';const [day,time='']=value.split('T');return `${day.split('-').reverse().join('/')} ${time.slice(0,5)}`}
const number=value=>new Intl.NumberFormat('pt-BR').format(value)
const emptyForm=date=>({model:'',side:'A',start:`${date}T07:00`,end:`${date}T15:20`,target:'',cycle_seconds:'',active:true,responsible:'',note:'',password:'',new_password:'',confirmation:'',change_password:false})

export default function Engineering({date}) {
  const [data,setData]=useState(null)
  const [history,setHistory]=useState([])
  const [section,setSection]=useState('plan')
  const [editor,setEditor]=useState(null)
  const [form,setForm]=useState(()=>emptyForm(date))
  const [errors,setErrors]=useState({})
  const [error,setError]=useState('')
  const [message,setMessage]=useState('')
  const [busy,setBusy]=useState(false)
  const [loading,setLoading]=useState(false)
  const [showInactive,setShowInactive]=useState(false)
  const [historyPage,setHistoryPage]=useState(1)
  const historyPages=Math.max(1,Math.ceil(history.length/2))
  const currentHistoryPage=Math.min(historyPage,historyPages)
  const visibleHistory=history.slice((currentHistoryPage-1)*2,currentHistoryPage*2)
  const root=useRef(null)
  const fields=useRef({})
  const saving=useRef(false)
  async function load() {
    setLoading(true);setError('')
    try {const d=await getEngineering();setData(d)} catch(e){setError(`Não foi possível carregar os cadastros: ${e.message}`)}
    try {setHistory(await getEngineeringHistory());setHistoryPage(1)} catch {setError('Não foi possível carregar o histórico. Tente atualizar os cadastros.')}
    setLoading(false)
  }
  useEffect(()=>{load()},[])
  useEffect(()=>{if(root.current)root.current.scrollTop=0;if(editor)fields.current[editor.action==='delete'?'responsible':editor.kind==='model'&&editor.record?'cycle_seconds':'model']?.focus()},[editor])
  useEffect(()=>{if(!busy&&/senha incorreta/i.test(error))fields.current.password?.focus()},[busy,error])
  function open(kind,record=null,action='save') {
    setEditor({kind,record,action,revision:data.revision});setErrors({});setError('');setMessage('')
    setForm({...emptyForm(date),...(record?{model:record.model,side:record.side||'A',start:record.start?.slice(0,16)||`${date}T07:00`,end:record.end?.slice(0,16)||`${date}T15:20`,target:record.target??'',cycle_seconds:record.cycle_seconds,active:record.active!==false}:{} )})
  }
  function close(){setEditor(null);setForm(emptyForm(date));setErrors({});setError('')}
  function change(name,value){
    setForm(prev=>{
      const next={...prev,[name]:value}
      if(name==='model'&&editor?.kind==='plan'){
        const cycle=data.models?.[value.trim()]
        if(cycle&&!cycle.deleted)next.cycle_seconds=cycle.cycle_seconds
      }
      if(name==='change_password'&&!value){next.new_password='';next.confirmation=''}
      return next
    })
    const filledCycle=name==='model'&&editor?.kind==='plan'&&data.models?.[value.trim()]&&!data.models[value.trim()].deleted
    setErrors(prev=>({...prev,[name]:undefined,...(filledCycle?{cycle_seconds:undefined}:{}),...(name==='change_password'?{new_password:undefined,confirmation:undefined}:{})}))
  }
  function focusError(next){const key=['model','side','start','end','target','cycle_seconds','responsible','note','password','new_password','confirmation'].find(name=>next[name]);fields.current[key]?.focus();fields.current[key]?.scrollIntoView({block:'center',behavior:'smooth'})}
  function validate(){
    const next={};const required=(key,label)=>{if(!String(form[key]??'').trim())next[key]=`Informe ${label}.`}
    if(editor.action!=='delete'){
      required('model','o modelo')
      if(editor.kind==='model'&&!editor.record&&data.models?.[form.model.trim()])next.model='Este modelo já possui cadastro. Cancele e use Editar na lista de ciclos (incluindo excluídos).'
      const cycle=Number(form.cycle_seconds)
      if(!Number.isFinite(cycle)||cycle<0.001||cycle>86400)next.cycle_seconds='Informe um ciclo entre 0,001 e 86.400 segundos.'
      if(editor.kind==='plan'){
        required('start','o início planejado');required('end','o fim planejado')
        const duration=new Date(form.end)-new Date(form.start)
        if(!next.start&&!next.end&&(!Number.isFinite(duration)||duration<=0||duration>86400000))next.end='O fim deve ser após o início, com intervalo de até 24 horas.'
        const target=Number(form.target)
        if(!Number.isInteger(target)||target<1||target>100000000)next.target='Informe uma meta inteira entre 1 e 100.000.000 peças.'
      }
    }
    required('responsible','o responsável');required('note','o motivo da alteração');required('password',editor.record?'a senha atual':'uma senha para este cadastro')
    if(!editor.record||form.change_password){
      if(editor.record)required('new_password','a nova senha')
      required('confirmation','a confirmação da senha')
      if(form.confirmation.trim()!==(editor.record?form.new_password:form.password).trim())next.confirmation='A confirmação deve ser igual à senha definida.'
    }
    return next
  }
  async function save(event){
    event.preventDefault();if(saving.current)return
    const next=validate();setErrors(next);setError('');setMessage('')
    if(Object.keys(next).length){focusError(next);return}
    saving.current=true;setBusy(true)
    const payload={revision:editor.revision,kind:editor.kind,action:editor.action,model:form.model.trim(),responsible:form.responsible.trim(),note:form.note.trim(),password:form.password,password_confirmation:form.confirmation,new_password:form.change_password?form.new_password:''}
    if(editor.record?.id)payload.id=editor.record.id
    if(editor.action!=='delete'){
      payload.cycle_seconds=Number(form.cycle_seconds)
      if(editor.kind==='plan')Object.assign(payload,{side:form.side,start:form.start,end:form.end,target:Number(form.target),active:form.active})
    }
    try{
      const d=await saveEngineering(payload);setData(d)
      const label=editor.kind==='plan'?`Planejamento do lado ${form.side}`:`Ciclo do modelo ${form.model}`
      setMessage(`${label} ${editor.action==='delete'?'excluído':'salvo'} com sucesso. Revisão ${d.revision}.`)
      setEditor(null);setForm(emptyForm(date))
      try{setHistory(await getEngineeringHistory())}catch{setError('Cadastro salvo. Não foi possível atualizar o histórico; use Atualizar cadastros.')}
    }catch(e){
      setError(e.message)
      if(/senha incorreta/i.test(e.message)){const next={password:'Senha incorreta. Confira a senha deste cadastro.'};setErrors(next);focusError(next)}
    }finally{saving.current=false;setBusy(false)}
  }
  function field(name,label,{type='text',options,optional=false,...props}={}){
    const id=`eng-${name}`,invalid=!!errors[name]
    const shared={id,name,value:String(form[name]??''),ref:el=>{fields.current[name]=el},'aria-invalid':invalid,'aria-describedby':invalid?`${id}-error`:undefined,'aria-required':!optional,onChange:e=>change(name,e.target.value),...props}
    return <div className={`eng-field ${invalid?'eng-field-invalid':''}`}>
      <label htmlFor={id}>{label}{!optional&&<span className="eng-required" aria-hidden="true"> *</span>}</label>
      {options?<select {...shared}>{options.map(([value,text])=><option value={value} key={value}>{text}</option>)}</select>:type==='textarea'?<textarea {...shared} rows={2}/>:<input {...shared} type={type}/>}
      {invalid&&<span id={`${id}-error`} className="eng-field-error">{errors[name]}</span>}
    </div>
  }
  const actions=(kind,record)=><div className="eng-row-actions"><button type="button" className="eng-button" onClick={()=>open(kind,record)}>Editar</button><button type="button" className="eng-button eng-text-danger" disabled={record.deleted} onClick={()=>open(kind,record,'delete')}>Excluir</button></div>
  const plans=(data?.plans||[]).filter(p=>showInactive||p.active).sort((a,b)=>b.start.localeCompare(a.start)||a.side.localeCompare(b.side))
  const models=Object.values(data?.models||{}).filter(m=>showInactive||!m.deleted).sort((a,b)=>a.model.localeCompare(b.model))
  const deleting=editor?.action==='delete'
  const editing=!!editor?.record
  const title=editor?`${deleting?'Excluir':editing?'Editar':'Novo'} ${editor.kind==='plan'?'planejamento':'ciclo do modelo'}`:''
  return <section ref={root} className="production-report engineering-page eng-workspace">
    <header className="eng-header"><div><span className="eng-eyebrow">ENGENHARIA</span><h2>Metas e planejamento</h2><p>Planeje a produção de cada lado e acompanhe os registros. Horário de Manaus.</p></div>{!editor&&<button className="eng-button" disabled={loading} onClick={load}>{loading?'Atualizando…':'Atualizar cadastros'}</button>}</header>
    {!editor&&<nav className="eng-tabs" aria-label="Seções de engenharia">{sections.map(([key,label])=><button key={key} className={section===key?'is-active':''} aria-pressed={section===key} onClick={()=>{setSection(key);setError('');setMessage('');setShowInactive(false);setHistoryPage(1)}}>{label}</button>)}</nav>}
    {error&&<div className="eng-alert eng-alert-error" role="alert">{error}</div>}
    {message&&<div className="eng-alert eng-alert-success" role="status">{message}</div>}
    {!data&&!loading&&<p className="eng-empty">Os cadastros ainda não foram carregados. Use Atualizar cadastros.</p>}
    {loading&&!data&&<p role="status">Carregando cadastros…</p>}
    {data&&editor&&<form noValidate onSubmit={save} className="eng-editor" aria-label={title}>
      <div className="eng-editor-heading"><div><span className="eng-eyebrow">{editor.kind==='plan'?'PLANEJAMENTOS':'CICLOS DOS MODELOS'}</span><h3>{title}</h3><p>{editing?`Modelo ${editor.record.model}${editor.record.side?` · Lado ${editor.record.side}`:''}`:'Preencha os campos abaixo. Os campos com * são obrigatórios.'}</p></div></div>
      {Object.values(errors).some(Boolean)&&<div role="alert" className="eng-alert eng-alert-error">Revise os campos destacados em vermelho antes de continuar.</div>}
      <fieldset disabled={busy}>
        {deleting?<div className="eng-delete-summary"><strong>{editor.kind==='plan'?`Lado ${form.side} · `:''}Modelo {form.model}</strong>{editor.kind==='plan'&&<p>{formatDate(form.start)} → {formatDate(form.end)} · Meta: {number(form.target)} peças</p>}<p>O cadastro sairá de uso e permanecerá no histórico. {editor.kind==='plan'?'Esta exclusão altera o OEE do período.':'Os ciclos dos planejamentos já salvos serão preservados.'}</p></div>:<section className="eng-form-section"><h4>Dados {editor.kind==='plan'?'do planejamento':'do ciclo'}</h4><div className="eng-form-grid">
          {field('model','Modelo',{maxLength:64,list:'engineering-models',readOnly:editor.kind==='model'&&editing,placeholder:'Ex.: 2516'})}
          {editor.kind==='plan'&&field('side','Lado',{options:[['A','Lado A'],['B','Lado B']]})}
          {editor.kind==='plan'&&field('start','Início planejado',{type:'datetime-local'})}
          {editor.kind==='plan'&&field('end','Fim planejado',{type:'datetime-local'})}
          {editor.kind==='plan'&&field('target','Meta de produção (peças)',{type:'number',min:1,max:100000000,step:1})}
          {field('cycle_seconds','Ciclo ideal (segundos/peça)',{type:'number',min:0.001,max:86400,step:'any'})}
          {editor.kind==='plan'&&<div className="eng-field"><label htmlFor="eng-active">Situação</label><select id="eng-active" name="active" value={String(form.active)} onChange={e=>change('active',e.target.value==='true')}><option value="true">Ativo</option><option value="false">Cancelado</option></select></div>}
        </div><p className="eng-hint">{editor.kind==='plan'?'A meta pertence apenas ao lado e ao período escolhidos. Para pausas planejadas, cadastre intervalos separados.':'Informe o tempo ideal de produção de uma peça. Alterar este ciclo não modifica os planos já salvos.'}</p></section>}
        <section className="eng-form-section"><h4>Responsabilidade e autorização</h4><div className="eng-form-grid">
          {field('responsible','Responsável',{maxLength:128,autoComplete:'name'})}
          {field('note','Motivo da alteração',{maxLength:2000,placeholder:'Ex.: Ajuste da meta de produção'})}
          {field('password',editing?'Senha atual do cadastro':'Defina a senha do cadastro',{type:'password',maxLength:256,autoComplete:editing?'current-password':'new-password'})}
          {!editing&&field('confirmation','Confirme a senha',{type:'password',maxLength:256,autoComplete:'new-password'})}
        </div>
        {editing&&!deleting&&<label className="eng-checkbox"><input type="checkbox" name="change_password" checked={form.change_password} onChange={e=>change('change_password',e.target.checked)}/>Alterar senha deste cadastro</label>}
        {editing&&form.change_password&&!deleting&&<div className="eng-form-grid eng-password-change">{field('new_password','Nova senha',{type:'password',maxLength:256,autoComplete:'new-password'})}{field('confirmation','Confirme a nova senha',{type:'password',maxLength:256,autoComplete:'new-password'})}</div>}
        <p className="eng-hint">{editing?'Use a senha deste cadastro para autorizar a alteração.':'Esta senha será solicitada para editar ou excluir este cadastro.'}</p></section>
      </fieldset>
      <footer className="eng-form-actions"><button type="button" className="eng-button" disabled={busy} onClick={close}>Cancelar</button><button type="submit" className={`eng-button eng-primary ${deleting?'eng-danger':''}`} disabled={busy}>{busy?'Salvando…':deleting?'Confirmar exclusão':'Salvar alterações'}</button></footer>
      <datalist id="engineering-models">{Object.values(data.models||{}).filter(m=>!m.deleted).map(m=><option key={m.model} value={m.model}/>)}</datalist>
    </form>}
    {data&&!editor&&section!=='history'&&<>
      <div className="eng-list-heading"><div><h3>{section==='plan'?'Planejamentos cadastrados':'Ciclos cadastrados'}</h3><p>{section==='plan'?'Metas independentes para os lados A e B, por data e horário.':'Tempo ideal de produção por modelo de capilar.'}</p></div><button className="eng-button eng-primary" disabled={loading} onClick={()=>open(section)}>{section==='plan'?'Novo planejamento':'Novo ciclo'}</button></div>
      <label className="eng-checkbox"><input type="checkbox" checked={showInactive} onChange={e=>setShowInactive(e.target.checked)}/>Mostrar {section==='plan'?'cancelados e excluídos':'excluídos'}</label>
      {section==='plan'?<div className="eng-plan-list">{plans.map(p=><article className="eng-plan-card" key={p.id}><div className="eng-card-heading"><div><span className="eng-side">LADO {p.side}</span><h4>Modelo {p.model}</h4></div><span className={`eng-status ${p.active?'is-active':''}`}>{p.deleted?'Excluído':p.active?'Ativo':'Cancelado'}</span></div><p className="eng-period">{formatDate(p.start)} → {formatDate(p.end)}</p><dl><div><dt>Meta de produção</dt><dd>{number(p.target)} <small>peças</small></dd></div><div><dt>Ciclo ideal</dt><dd>{number(p.cycle_seconds)} <small>s/peça</small></dd></div></dl><footer><span>Revisão {p.revision}</span>{actions('plan',p)}</footer></article>)}{!plans.length&&<p className="eng-empty">Nenhum planejamento para exibir. Use Novo planejamento para cadastrar uma meta.</p>}</div>:<div className="eng-cycle-list">{models.map(m=><article className="eng-cycle-card" key={m.model}><div><h4>Modelo {m.model}</h4><p>{number(m.cycle_seconds)} s/peça · Revisão {m.revision}{m.deleted?' · Excluído':''}</p></div>{actions('model',m)}</article>)}{!models.length&&<p className="eng-empty">Nenhum ciclo cadastrado. Use Novo ciclo para começar.</p>}</div>}
    </>}
    {data&&!editor&&section==='history'&&<><div className="eng-list-heading"><div><h3>Histórico de alterações</h3><p>Últimos 100 registros. As revisões anteriores são preservadas.</p></div></div><nav className="eng-pagination" aria-label="Paginação do histórico"><button className="eng-button" disabled={currentHistoryPage===1} onClick={()=>setHistoryPage(currentHistoryPage-1)}>Anterior</button><span role="status">Página {currentHistoryPage} de {historyPages} · {history.length} registros</span><button className="eng-button" disabled={currentHistoryPage===historyPages} onClick={()=>setHistoryPage(currentHistoryPage+1)}>Próxima</button></nav><div className="eng-history">{visibleHistory.map(h=><article key={h.revision}><div className="eng-history-meta"><strong>Revisão {h.revision}</strong><time>{formatDate(h.created_at)}</time></div><h4>{h.responsible}</h4><p>{h.note.replace(/^(Cadastro \/ edição|Exclusão) · plan [^:]+: /,'$1 de planejamento: ').replace(/^(Cadastro \/ edição|Exclusão) · model ([^:]+): /,'$1 do ciclo $2: ')}</p></article>)}{!history.length&&<p className="eng-empty">Nenhuma alteração registrada.</p>}</div></>}
  </section>
}
