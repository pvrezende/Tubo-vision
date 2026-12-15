import unittest
from datetime import datetime as D
from api.app.oee import calculate_oee

class OeeTests(unittest.TestCase):
    def test_known_factors_and_different_side(self):
        windows=[(D(2026,10,5,7),D(2026,10,5,8))]
        segments=[(windows[0][0],D(2026,10,5,7,30),'EM_PRODUCAO'),(D(2026,10,5,7,30),windows[0][1],'MAQUINA_PARADA')]
        plan=dict(id='p',side='A',model='2517',start='2026-10-05T07:00:00',end='2026-10-05T08:00:00',cycle_seconds=10,target=180,active=True)
        items=[dict(side='A',timestamp_fim=D(2026,10,5,7,1),model_name='2517',resultado='APROVADO' if i<81 else 'REPROVADO') for i in range(90)]
        r=calculate_oee('A',windows,segments,items,[plan])
        self.assertEqual(r['availability_pct'],50)
        self.assertEqual(r['performance_pct'],50)
        self.assertEqual(r['quality_pct'],90)
        self.assertEqual(r['oee_pct'],22.5)
        self.assertIsNone(calculate_oee('B',windows,segments,items,[plan])['oee_pct'])

    def test_missing_coverage_and_partial_target(self):
        w=[(D(2026,10,5,7),D(2026,10,5,7,30))]
        p=dict(id='p',side='A',model='M',start='2026-10-05T07:00:00',end='2026-10-05T08:00:00',cycle_seconds=10,target=100,active=True)
        r=calculate_oee('A',w,[],[],[p])
        self.assertEqual(r['planned_seconds'],1800)
        self.assertIsNone(r['oee_pct'])
        self.assertIsNone(r['target_attainment_pct'])
        self.assertTrue(r['partial'])

    def test_mixed_model_cycles_are_weighted(self):
        w=[(D(2026,10,5,7),D(2026,10,5,9))]
        plans=[dict(id=str(h),side='A',model=m,start=f'2026-10-05T0{h}:00:00',end=f'2026-10-05T0{h+1}:00:00',cycle_seconds=c,target=1,active=True) for h,m,c in [(7,'M',20),(8,'N',40)]]
        items=[dict(side='A',timestamp_fim=D(2026,10,5,h,1),model_name=m,resultado='APROVADO') for h,m in [(7,'M'),(8,'N')]]
        r=calculate_oee('A',w,[(w[0][0],w[0][1],'EM_PRODUCAO')],items,plans)
        self.assertAlmostEqual(r['performance_pct'],60/7200*100)

    def test_overlap_outside_plan_does_not_invalidate_oee(self):
        from api.app.production_report import build_report
        periods=[dict(side='A',started_at=D(2026,10,5,7),finished_at=D(2026,10,5,8),state='EM_PRODUCAO'),
                 dict(side='A',started_at=D(2026,10,5,9),finished_at=D(2026,10,5,10),state='EM_PRODUCAO'),
                 dict(side='A',started_at=D(2026,10,5,9,30),finished_at=D(2026,10,5,10),state='MAQUINA_PARADA')]
        plan=dict(id='p',side='A',model='M',start='2026-10-05T07:00:00',end='2026-10-05T08:00:00',cycle_seconds=10,target=100,active=True)
        items=[dict(side='A',timestamp_fim=D(2026,10,5,7,1),model_name='M',resultado='APROVADO')]
        r=build_report(D(2026,10,5),D(2026,10,6),'todos',periods,items,D(2026,10,6),[plan])['sides'][0]
        self.assertEqual(r['overlap_seconds'],1800)
        self.assertEqual(r['engineering']['availability_pct'],100)
        plan.update(start='2026-10-05T09:00:00',end='2026-10-05T10:00:00')
        r=build_report(D(2026,10,5),D(2026,10,6),'todos',periods,items,D(2026,10,6),[plan])['sides'][0]
        self.assertIsNone(r['engineering']['availability_pct'])

if __name__=='__main__': unittest.main()
