import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ai_module'))
from vision.shift_schedule import current_shift, load_settings, save_settings, schedule_status
from vision.shift_schedule import shift_access, save_extra, default_weekly_extra, save_weekly_extra, active_extras
from services.shift_service import ShiftServiceMixin


class ShiftsTests(unittest.TestCase):
    def test_weekly_friday_exception_and_next_week_resume(self):
        with tempfile.TemporaryDirectory() as root:
            data = default_weekly_extra()
            for day in range(5): data['rules']['1']['days'][str(day)]['enabled'] = True
            data['rules']['1']['excluded_dates'] = ['2026-10-02']
            save_weekly_extra(root, data)
            for stamp, expected in [('2026-10-01T16:59',True),('2026-10-01T17:00',False),
                                     ('2026-10-02T15:30',False),('2026-10-09T15:59',True),
                                     ('2026-10-09T16:00',False),('2026-10-03T16:00',False)]:
                with self.subTest(stamp=stamp):
                    self.assertEqual(bool(active_extras(root, datetime.fromisoformat(stamp))),expected)

    def test_other_shifts_overnight_and_exclusion_uses_start_date(self):
        with tempfile.TemporaryDirectory() as root:
            data = default_weekly_extra()
            data['rules']['2']['days']['3']['enabled'] = True
            save_weekly_extra(root, data)
            self.assertEqual(active_extras(root, datetime(2026,10,2,0,30))[0]['shift'],'2')
            self.assertFalse(active_extras(root, datetime(2026,10,2,1)))
            data['rules']['2']['excluded_dates'] = ['2026-10-01']
            save_weekly_extra(root, data)
            self.assertFalse(active_extras(root, datetime(2026,10,2,0,30)))

    def test_invalid_weekly_schedule_cannot_be_saved(self):
        with tempfile.TemporaryDirectory() as root:
            data = default_weekly_extra()
            data['rules']['3']['days']['0']['end'] = '25:00'
            with self.assertRaises(ValueError): save_weekly_extra(root, data)

    def test_extra_overrides_only_selected_day_and_window(self):
        with tempfile.TemporaryDirectory() as root:
            data = load_settings(root)
            data['2'] = {'enabled': False, 'reason': 'Sem equipe'}
            save_settings(root, data)
            save_extra(root, True, '2026-10-01', 'Extra autorizado')
            for date, time, allowed in [('2026-10-01','15:20',True), ('2026-10-01','16:59',True),
                                        ('2026-10-01','17:00',False), ('2026-10-02','16:00',False)]:
                shift, entry = shift_access(root, datetime.fromisoformat(date+'T'+time))
                self.assertEqual(shift, '2')
                self.assertEqual(entry['enabled'], allowed)
            save_extra(root, False, '2026-10-01', '')
            self.assertFalse(shift_access(root, datetime(2026,10,1,17))[1]['enabled'])

    def test_dialog_is_foreground_modal_and_centered(self):
        app = ShiftServiceMixin()
        app.root = Mock()
        app.root.winfo_rootx.return_value = 10
        app.root.winfo_rooty.return_value = 20
        app.root.winfo_width.return_value = 1000
        app.root.winfo_height.return_value = 700
        window = Mock()
        window.winfo_reqwidth.return_value = 400
        window.winfo_reqheight.return_value = 200
        app._present_shift_dialog(window)
        window.transient.assert_called_once_with(app.root)
        window.geometry.assert_called_once_with('+310+270')
        window.attributes.assert_called_once_with('-topmost', True)
        window.grab_set.assert_called_once()
        window.focus_force.assert_called_once()

    def test_boundaries_and_overnight(self):
        for value, expected in [('06:59:59','3'), ('07:00:00','1'), ('08:41:00','1'),
                                ('15:19:59','1'), ('15:20:00','2'), ('23:26:59','2'),
                                ('23:27:00','3'), ('00:00:00','3')]:
            with self.subTest(value=value):
                self.assertEqual(current_shift(datetime.fromisoformat('2026-10-01T'+value)), expected)

    def test_utc_is_converted_to_manaus(self):
        self.assertEqual(current_shift(datetime(2026,10,1,10,59,tzinfo=timezone.utc)), '3')
        self.assertEqual(current_shift(datetime(2026,10,1,11,0,tzinfo=timezone.utc)), '1')

    def test_default_and_shared_block_reason(self):
        with tempfile.TemporaryDirectory() as root:
            data = load_settings(root)
            self.assertTrue(all(item['enabled'] for item in data.values()))
            data['2'] = {'enabled': False, 'reason': 'Sem expediente por decisão da liderança'}
            save_settings(root, data)
            self.assertEqual(load_settings(root), data)
            self.assertFalse(schedule_status(root, datetime(2026,10,1,16))['shifts']['2']['enabled'])

    def test_reason_required_and_bad_file_blocks(self):
        with tempfile.TemporaryDirectory() as root:
            data = load_settings(root)
            data['1']['enabled'] = False
            with self.assertRaises(ValueError): save_settings(root, data)
            directory = Path(root)/'configs'
            directory.mkdir()
            (directory/'production_shifts.json').write_text('{')
            self.assertTrue(all(not item['enabled'] for item in load_settings(root).values()))

    def test_disabled_shift_rejects_tests_and_updates_selected_turno(self):
        with tempfile.TemporaryDirectory() as root:
            data = load_settings(root)
            data['2'] = {'enabled': False, 'reason': 'Sem equipe'}
            save_settings(root, data)
            app = ShiftServiceMixin()
            app.cfg = SimpleNamespace(root_dir=root)
            app.selected_turno = Mock()
            app._set_status_text = Mock()
            with patch('vision.shift_schedule.now_local', return_value=datetime(2026,10,1,17)):
                self.assertFalse(app._current_shift_allowed())
            app.selected_turno.set.assert_called_once_with('2')
            self.assertIn('Sem equipe', app._set_status_text.call_args.args[0])

    def test_operator_normal_work_crosses_shift_and_ends_earlier_friday(self):
        with tempfile.TemporaryDirectory() as root:
            data = load_settings(root)
            data['2'] = {'enabled': False, 'reason': 'Sem equipe'}
            save_settings(root, data)
            for stamp, allowed in [('2026-10-01T16:59', True), ('2026-10-01T17:00', False),
                                   ('2026-10-02T15:59', True), ('2026-10-02T16:00', False)]:
                shift, entry = shift_access(root, datetime.fromisoformat(stamp))
                self.assertEqual(shift, '2')
                self.assertEqual(entry['enabled'], allowed)
                self.assertFalse(entry['extra'])

    def test_end_of_work_alert_without_clock_shift_change(self):
        with tempfile.TemporaryDirectory() as root:
            app = ShiftServiceMixin()
            app.cfg = SimpleNamespace(root_dir=root)
            app.selected_turno = Mock(); app.shift_status_var = Mock(); app.root = Mock()
            app._show_shift_notice = Mock()
            for stamp in ['2026-10-01T16:59','2026-10-01T17:00']:
                with patch('services.shift_service.now_local', return_value=datetime.fromisoformat(stamp)):
                    app._shift_tick()
            self.assertIn('Fim do expediente', app._show_shift_notice.call_args.args[0])

    def test_notice_at_start_and_transition_not_midnight(self):
        with tempfile.TemporaryDirectory() as root:
            app = ShiftServiceMixin()
            app.cfg = SimpleNamespace(root_dir=root)
            app.selected_turno = Mock()
            app.shift_status_var = Mock()
            app.root = Mock()
            app._show_shift_notice = Mock()
            for value in ['2026-10-01T23:27', '2026-10-02T00:00', '2026-10-02T07:00']:
                with patch('services.shift_service.now_local', return_value=datetime.fromisoformat(value)):
                    app._shift_tick()
            self.assertEqual(app._show_shift_notice.call_count, 2)

    def test_cancelled_worker_releases_processing_state(self):
        app = ShiftServiceMixin()
        app.processing_track_ids = {12}
        app.queued_track_ids = {12}
        app.object_tracks = {12: dict(processing=True, queued=True, tested=True)}
        app._set_status_text = Mock()
        app._finish_processing = Mock()
        app._cancel_shift_job(12, 'Sem expediente')
        self.assertFalse(app.processing_track_ids)
        self.assertFalse(app.queued_track_ids)
        self.assertFalse(app.object_tracks[12]['tested'])
        app._finish_processing.assert_called_once()
