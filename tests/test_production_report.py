import unittest
from datetime import datetime as D
from api.app.production_report import build_report


class ReportTests(unittest.TestCase):
    def test_duplicate_id_not_counted_twice_but_next_id_is_new_piece(self):
        items=[dict(instance_id='line1',side='A',item_id=str(i),timestamp_fim=D(2026,10,2,7),resultado='APROVADO') for i in (1,1,2)]
        r=build_report(D(2026,10,2),D(2026,10,3),'todos',[],items,D(2026,10,4))['sides'][0]
        self.assertEqual(r['total'],2)
    def test_clips_cross_day_and_keeps_sides_separate(self):
        periods = [dict(side='A', started_at=D(2026,10,1,23), finished_at=D(2026,10,2,8), state='EM_PRODUCAO')]
        inspections = [dict(side=s, timestamp_fim=D(2026,10,2,7), resultado=r, model_name='2517') for s,r in [('A','APROVADO'),('B','REPROVADO')]]
        result = build_report(D(2026,10,2), D(2026,10,3), 'todos', periods, inspections, D(2026,10,3))
        a,b = result['sides']
        self.assertEqual(a['states']['EM_PRODUCAO'], 8*3600)
        self.assertEqual(a['unrecorded_seconds'], 16*3600)
        self.assertEqual(a['approved'], 1)
        self.assertEqual(b['rejected'], 1)
        self.assertIsNone(a['oee'])

    def test_shift_boundary_and_no_future_time(self):
        periods = [dict(side='A', started_at=D(2026,10,2,7), finished_at=None, state='EM_PRODUCAO')]
        inspections = [dict(side='A',timestamp_fim=D(2026,10,2,15,20),resultado='APROVADO')]
        r = build_report(D(2026,10,2),D(2026,10,3),'1',periods,inspections,D(2026,10,2,16))['sides'][0]
        self.assertEqual(r['states']['EM_PRODUCAO'], 30000)
        self.assertEqual(r['total'],0)

    def test_overlap_not_double_counted_and_missing_not_stopped(self):
        periods = [dict(side='B',started_at=D(2026,10,2,7),finished_at=D(2026,10,2,9),state='EM_PRODUCAO'),dict(side='B',started_at=D(2026,10,2,8),finished_at=D(2026,10,2,10),state='MAQUINA_PARADA')]
        r = build_report(D(2026,10,2),D(2026,10,3),'todos',periods,[],D(2026,10,2,12))['sides'][1]
        self.assertEqual(sum(r['states'].values()),10800)
        self.assertEqual(r['overlap_seconds'],3600)
        self.assertEqual(r['unrecorded_seconds'],9*3600)
        self.assertIsNone(r['quality_pct'])

    def test_productivity_counts_only_tests_in_running_intervals(self):
        periods = [dict(side='A',started_at=D(2026,10,2,7),finished_at=D(2026,10,2,8),state='EM_PRODUCAO')]
        inspections = [dict(side='A',timestamp_fim=D(2026,10,2,h),resultado='APROVADO') for h in (7,8,9)]
        r=build_report(D(2026,10,2),D(2026,10,3),'todos',periods,inspections,D(2026,10,3))['sides'][0]
        self.assertEqual(r['total'],3)
        self.assertEqual(r['tests_per_running_hour'],1)

    def test_night_shift_civil_date_windows(self):
        periods=[dict(side='A',started_at=D(2026,10,1),finished_at=D(2026,10,4),state='EM_PRODUCAO')]
        r=build_report(D(2026,10,2),D(2026,10,3),'3',periods,[],D(2026,10,4))['sides'][0]
        self.assertEqual(r['states']['EM_PRODUCAO'],(7*60+33)*60)

    def test_empty_period_has_no_fabricated_quality_or_oee(self):
        r=build_report(D(2026,10,2),D(2026,10,3),'todos',[],[],D(2026,10,4))['sides'][0]
        self.assertEqual(r['unrecorded_seconds'],86400)
        self.assertEqual(r['states']['MAQUINA_PARADA'],0)
        self.assertIsNone(r['quality_pct'])
        self.assertIsNone(r['tests_per_running_hour'])

if __name__ == '__main__': unittest.main()
