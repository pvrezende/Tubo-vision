"""Historical report calculations. All inputs use factory local naive time."""
from datetime import timedelta
from bisect import bisect_right

STATES = ('EM_PRODUCAO', 'MAQUINA_PARADA', 'EM_MANUTENCAO', 'MAQUINA_DESLIGADA', 'ESTADO_ELETRICO_INCONSISTENTE')


def build_report(start, end, shift, periods, inspections, now, plans=None):
    from .oee import calculate_oee
    seen = set()
    unique = []
    for item in inspections:
        key = (item.get('instance_id'), item.get('side'), item.get('item_id'))
        if item.get('item_id'):
            if key in seen: continue
            seen.add(key)
        unique.append(item)
    inspections = unique
    end = min(end, now)
    windows = []
    day = start
    while day < end:
        ranges = {'1': [(420,920)], '2': [(920,1407)], '3': [(0,420),(1407,1440)]}.get(shift, [(0,1440)])
        for a,b in ranges:
            lo,hi = day+timedelta(minutes=a), min(day+timedelta(minutes=b),end)
            if hi > lo: windows.append((lo,hi))
        day += timedelta(days=1)
    selected_seconds = sum((b-a).total_seconds() for a,b in windows)
    sides = []
    for side in ('A','B'):
        states = {state:0.0 for state in STATES}
        daily = {}
        models = {}
        history = []
        segments = []
        overlap = 0
        overlap_intervals = []
        def daily_row(date):
            return daily.setdefault(date, dict(date=date, total=0, approved=0, rejected=0, running_seconds=0, stopped_seconds=0, recorded_seconds=0))
        rows = [p for p in periods if p.get('side') == side]
        for lo,hi in windows:
            events = {}
            for index,p in enumerate(rows):
                a,b = max(lo,p['started_at']), min(hi,p.get('finished_at') or now)
                if b <= a: continue
                events.setdefault(a,[]).append((index,True))
                events.setdefault(b,[]).append((index,False))
            active = set()
            points = sorted(events)
            for i,a in enumerate(points[:-1]):
                for index,add in events[a]:
                    if add: active.add(index)
                    else: active.discard(index)
                if not active: continue
                b = points[i+1]
                seconds = (b-a).total_seconds()
                if len(active)>1:
                    overlap += seconds
                    overlap_intervals.append((a,b))
                p = rows[max(active,key=lambda j:(rows[j]['started_at'],j))]
                state = p['state'] if p['state'] in STATES else 'ESTADO_ELETRICO_INCONSISTENTE'
                states[state] += seconds
                segments.append((a,b,state))
                d = daily_row(a.date().isoformat())
                d['recorded_seconds'] += seconds
                if state == 'EM_PRODUCAO': d['running_seconds'] += seconds
                if state == 'MAQUINA_PARADA': d['stopped_seconds'] += seconds
                if state != 'EM_PRODUCAO':
                    history.append(dict(start=a.isoformat(), end=b.isoformat(), state=state, seconds=seconds, reason=p.get('stop_reason') or 'Sem motivo informado', detail=p.get('stop_reason_detail') or ''))
        segment_starts = [s[0] for s in segments]
        running_tests = 0
        for item in inspections:
            if item.get('side') != side: continue
            stamp = item['timestamp_fim']
            if not any(a <= stamp < b for a,b in windows): continue
            result = item.get('capilar_result') or item.get('resultado')
            if result not in ('APROVADO','REPROVADO'): continue
            d = daily_row(stamp.date().isoformat())
            model = item.get('model_name') or 'Não informado'
            m = models.setdefault(model,dict(model=model,total=0,approved=0,rejected=0))
            for bucket in (d,m):
                bucket['total'] += 1
                bucket['approved' if result=='APROVADO' else 'rejected'] += 1
            index = bisect_right(segment_starts,stamp)-1
            if index>=0 and stamp < segments[index][1] and segments[index][2]=='EM_PRODUCAO': running_tests += 1
        total = sum(m['total'] for m in models.values())
        approved = sum(m['approved'] for m in models.values())
        recorded = sum(states.values())
        sides.append(dict(side=side,total=total,approved=approved,rejected=total-approved,
            quality_pct=100*approved/total if total else None, states=states,
            selected_seconds=selected_seconds,recorded_seconds=recorded,
            unrecorded_seconds=max(0,selected_seconds-recorded),overlap_seconds=overlap,
            running_share_pct=100*states['EM_PRODUCAO']/recorded if recorded else None,
            running_tests=running_tests,
            tests_per_running_hour=running_tests*3600/states['EM_PRODUCAO'] if states['EM_PRODUCAO'] else None,
            availability=None,performance=None,oee=None,
            engineering=calculate_oee(side,windows,segments,inspections,plans or [],overlap_intervals),
            daily=sorted(daily.values(),key=lambda d:d['date']),models=sorted(models.values(),key=lambda m:m['model']),history=history))
    return dict(start=start.date().isoformat(),end_exclusive=end.isoformat(),shift=shift,generated_at=now.isoformat(),sides=sides)
