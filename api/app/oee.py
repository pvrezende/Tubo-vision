"""OEE for distinct production sides using dated engineering plan snapshots."""
from datetime import datetime


def calculate_oee(side, windows, segments, inspections, plans, overlap_intervals=()):
    selected = []
    planned = running = covered = ideal = 0.0
    total = approved = outside = mismatched = 0
    partial = False
    planned_overlap = 0.0
    for plan in plans:
        if plan['side'] != side or not plan.get('active',True): continue
        start,end = datetime.fromisoformat(plan['start']),datetime.fromisoformat(plan['end'])
        intervals = [(max(a,start),min(b,end)) for a,b in windows if max(a,start)<min(b,end)]
        if not intervals: continue
        seconds=sum((b-a).total_seconds() for a,b in intervals)
        partial |= seconds < (end-start).total_seconds()
        planned += seconds
        selected.append({**plan,'consulted_seconds':seconds,'intervals':intervals,'produced':0,'approved':0})
        for a,b in intervals:
            planned_overlap += sum(max(0,(min(b,hi)-max(a,lo)).total_seconds()) for lo,hi in overlap_intervals)
            for lo,hi,state in segments:
                sec=max(0,(min(b,hi)-max(a,lo)).total_seconds())
                covered += sec
                if state=='EM_PRODUCAO': running += sec
    for item in inspections:
        if item.get('side')!=side: continue
        t=item['timestamp_fim']
        if not any(a<=t<b for a,b in windows): continue
        result=item.get('capilar_result') or item.get('resultado')
        if result not in ('APROVADO','REPROVADO'): continue
        plan=next((p for p in selected if any(a<=t<b for a,b in p['intervals'])),None)
        if plan is None:
            outside+=1
            continue
        total+=1
        approved+=int(result=='APROVADO')
        plan['produced']+=1
        plan['approved']+=int(result=='APROVADO')
        if item.get('model_name') != plan['model']: mismatched+=1
        else: ideal+=plan['cycle_seconds']
    reasons=[]
    complete=planned>0 and abs(covered-planned)<0.01 and planned_overlap==0
    if not planned: reasons.append('Sem planejamento no período selecionado.')
    if planned-covered>0.01: reasons.append('Há tempo planejado sem registros da máquina.')
    if planned_overlap: reasons.append('Há estados sobrepostos no planejamento; revisar registros antes de calcular OEE.')
    if mismatched: reasons.append(f'{mismatched} peças de modelo diferente do planejado.')
    availability=running/planned if complete else None
    performance=ideal/running if complete and running>0 and not mismatched else None
    quality=approved/total if total else None
    if planned and not running: reasons.append('Sem tempo em operação para calcular performance.')
    if planned and not total: reasons.append('Sem peças no planejamento para calcular qualidade.')
    if performance is not None and performance>1: reasons.append('Performance acima de 100%: conferir ciclo ideal e contagem.')
    target=sum(p['target'] for p in selected)
    for p in selected: p.pop('intervals')
    return dict(planned_seconds=planned,running_seconds=running,covered_seconds=covered,
        planned_pieces=total,approved=approved,outside_plan_pieces=outside,model_mismatch=mismatched,
        availability_pct=availability*100 if availability is not None else None,
        performance_pct=performance*100 if performance is not None else None,
        quality_pct=quality*100 if quality is not None else None,
        oee_pct=availability*performance*quality*100 if all(x is not None for x in (availability,performance,quality)) else None,
        target=target,target_attainment_pct=total/target*100 if target and not partial else None,
        partial=partial,reasons=reasons,plans=selected)
