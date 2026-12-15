import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ai_module'))
from services.focus_service import FocusServiceMixin
from vision.focus_settings import load_focus, save_focus


class FocusTests(unittest.TestCase):
    def test_startup_recovers_exposure_without_reenabling_autofocus(self):
        self.app.camera_focus_cycle_active = False
        self.app._camera_log = Mock()
        self.app._disable_camera_automatic_controls()
        self.cap.set.assert_any_call(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
        self.cap.set.assert_any_call(cv2.CAP_PROP_FOCUS, 123.0)
        self.assertFalse(any(call.args[0] == cv2.CAP_PROP_EXPOSURE for call in self.cap.set.call_args_list))
        self.assertFalse(any(call.args == (cv2.CAP_PROP_AUTOFOCUS, 1) for call in self.cap.set.call_args_list))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = FocusServiceMixin()
        self.app.cfg = SimpleNamespace(root_dir=Path(self.temp.name), instance=SimpleNamespace(line_number=1))
        self.app.camera_io_lock = threading.Lock()
        self.cap = Mock()
        self.cap.set.return_value = True
        self.cap.getBackendName.return_value = 'MSMF'
        self.cap.get.side_effect = lambda prop: 0.0 if prop == cv2.CAP_PROP_AUTOFOCUS else 123.0
        self.app._get_camera_capture = lambda: self.cap
        self.app.camera_focus_status_var = SimpleNamespace(set=lambda value: None)
        self.app._set_status_text = Mock()
        self.app._get_latest_camera_frame = lambda: np.ones((10, 10, 3), dtype=np.uint8)
        self.app._frame_focus_score = lambda frame: 80.0
        self.app.camera_blur_min_score_var = SimpleNamespace(get=lambda: 18.0)
        self.app.camera_focus_cycle_active = True

    def test_operator_confirmation_accepts_visually_good_focus(self):
        self.app._frame_focus_score = lambda frame: 0.0
        self.app._finish_focus_search(self.cap, 0, confirmed=True)
        self.assertEqual(load_focus(self.app.cfg.root_dir, 1, 0), 123)

    def test_stable_saved_focus_does_not_resend_commands(self):
        self.app.camera_focus_cycle_active = False
        self.app._maintain_saved_focus(self.cap, 123)
        self.cap.set.assert_not_called()

    def test_delayed_monitor_cannot_restore_focus_from_before_confirmation(self):
        self.app.camera_focus_cycle_active = False
        self.app._focus_generation = 2
        self.app._maintain_saved_focus(self.cap, 80, generation=1)
        self.cap.set.assert_not_called()

    def test_saved_focus_is_monitored_even_if_model_disables_lock(self):
        save_focus(self.app.cfg.root_dir, 1, 0, 123)
        self.app.camera_focus_cycle_active = False
        self.app.inspector = SimpleNamespace(camera=SimpleNamespace(current_index=0))
        self.app.camera_focus_lock_enabled_var = SimpleNamespace(get=lambda: False)
        with patch('services.focus_service.threading.Thread') as worker:
            self.app._manage_camera_focus_during_preview(None, True)
        worker.return_value.start.assert_called_once()
        self.assertEqual(worker.call_args.kwargs['args'][:2], (self.cap, 123))

    def test_drift_is_reported_without_moving_lens_during_production(self):
        self.app.camera_focus_cycle_active = False
        state = {cv2.CAP_PROP_AUTOFOCUS: 1, cv2.CAP_PROP_FOCUS: 80}
        self.cap.get.side_effect = lambda prop: state[prop]
        self.cap.set.side_effect = lambda prop, value: state.update({prop: value}) or True
        self.app._maintain_saved_focus(self.cap, 123)
        self.cap.set.assert_not_called()
        self.assertIn('foco', self.app._set_status_text.call_args.args[0].lower())

    def test_missing_saved_focus_never_calls_legacy_focus_commands(self):
        self.app.camera_focus_cycle_active = False
        self.app.inspector = SimpleNamespace(camera=SimpleNamespace(current_index=0))
        self.app._manage_camera_focus_during_preview(None, True)
        self.cap.set.assert_not_called()

    def test_legacy_forced_lock_callback_cannot_move_lens(self):
        self.app.camera_focus_cycle_active = False
        self.app.inspector = SimpleNamespace(camera=SimpleNamespace(current_index=0))
        self.app._apply_camera_focus_lock(force=True)
        self.cap.set.assert_not_called()

    def test_confirmation_rejects_autofocus_still_enabled(self):
        self.cap.get.side_effect = lambda prop: 1 if prop == cv2.CAP_PROP_AUTOFOCUS else 123
        self.app._finish_focus_search(self.cap, 0, confirmed=True)
        self.assertIsNone(load_focus(self.app.cfg.root_dir, 1, 0))

    def test_focus_is_locked_saved_and_restored_for_same_camera(self):
        self.app._finish_focus_search(self.cap, 0)
        self.assertEqual(load_focus(self.app.cfg.root_dir, 1, 0), 123.0)
        self.assertNotIn(((cv2.CAP_PROP_AUTOFOCUS, 0),), [tuple(c)[:1] for c in self.cap.set.call_args_list])
        self.cap.set.assert_any_call(cv2.CAP_PROP_FOCUS, 123.0)
        self.assertFalse(self.app.camera_focus_cycle_active)
        self.assertTrue(self.app._restore_saved_camera_focus(0))

    def test_other_line_and_camera_do_not_share_focus(self):
        save_focus(self.app.cfg.root_dir, 1, 0, 123)
        save_focus(self.app.cfg.root_dir, 2, 1, 87)
        self.assertEqual(load_focus(self.app.cfg.root_dir, 1, 0), 123)
        self.assertEqual(load_focus(self.app.cfg.root_dir, 2, 1), 87)
        self.assertIsNone(load_focus(self.app.cfg.root_dir, 1, 1))

    def test_unsupported_driver_does_not_report_saved_focus(self):
        self.cap.set.return_value = False
        self.app._finish_focus_search(self.cap, 0)
        self.assertIsNone(load_focus(self.app.cfg.root_dir, 1, 0))
        self.assertIn('driver', self.app._set_status_text.call_args.args[0].lower())

    def test_blurry_image_does_not_overwrite_previous_good_focus(self):
        save_focus(self.app.cfg.root_dir, 1, 0, 80)
        self.app._frame_focus_score = lambda frame: 2.0
        self.app._finish_focus_search(self.cap, 0)
        self.assertEqual(load_focus(self.app.cfg.root_dir, 1, 0), 80)

    def test_replaced_camera_does_not_receive_old_focus_callback(self):
        old_cap = Mock()
        self.app._finish_focus_search(old_cap, 0)
        self.cap.set.assert_not_called()
        self.assertIsNone(load_focus(self.app.cfg.root_dir, 1, 0))

    def test_restore_reports_driver_ignoring_saved_position(self):
        save_focus(self.app.cfg.root_dir, 1, 0, 80)
        self.app.camera_focus_cycle_active = False
        self.cap.get.return_value = 123
        self.assertFalse(self.app._restore_saved_camera_focus(0))

    def test_new_search_does_not_restore_previous_focus_while_autofocusing(self):
        save_focus(self.app.cfg.root_dir, 1, 0, 80)
        self.assertIsNone(self.app._restore_saved_camera_focus(0))
        self.cap.set.assert_not_called()

    def test_focus_starts_only_after_camera_restart_and_finishes_on_timer(self):
        self.app._reset_auto_state = Mock()
        self.app._set_camera_runtime_status = Mock()
        self.app._start_camera_reader_worker = Mock()
        self.app.root = SimpleNamespace(after=Mock())
        self.app._queue_finish_focus_search = lambda cap, index: self.app._finish_focus_search(cap, index)
        self.app.camera_focus_restart_in_progress = True
        self.app._begin_focus_after_restart(0, self.cap, True)
        self.app._start_camera_reader_worker.assert_called_once_with(force=True)
        self.assertFalse(self.app.camera_focus_restart_in_progress)
        self.assertTrue(self.app.camera_focus_cycle_active)
        self.assertIsNone(load_focus(self.app.cfg.root_dir, 1, 0))
        delay, finish = self.app.root.after.call_args.args
        self.assertEqual(delay, 4000)
        finish()
        self.assertEqual(load_focus(self.app.cfg.root_dir, 1, 0), 123)

    def test_restart_releases_capture_before_opening_same_index(self):
        events = []
        self.app.inspector = SimpleNamespace(camera=SimpleNamespace(release=lambda: events.append('release')))
        self.app._stop_camera_reader_worker = lambda **kw: events.append('stop_reader')
        self.app._reset_camera_frame_buffer = lambda: events.append('clear_buffer')
        self.app._install_validated_camera_capture = lambda index: events.append(('open', index))
        self.app._tune_camera_capture_for_production = lambda: None
        self.app._set_camera_autofocus_enabled = lambda value: events.append('enable_autofocus') or True
        self.app._ui_submit = lambda key, callback: callback()
        self.app._begin_focus_after_restart = lambda index, cap, accepted: events.append(('autofocus', index))
        self.app._restart_capture_for_focus(1)
        self.assertEqual(events, ['stop_reader', 'release', 'clear_buffer', ('open', 1), 'enable_autofocus', ('autofocus', 1)])


if __name__ == '__main__':
    unittest.main()
