"""ROI coordinates and per-line persistence, without opening cameras."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import queue
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_module"))
from vision import roi_settings
from vision.config import ROIConfig, load_config
from vision.roi import crop_roi, draw_roi
from services.settings_service import SettingsServiceMixin
from services.camera_service import CameraServiceMixin
from ui.roi_editor import ROIEditor
import tkinter as tk


class RoiTests(unittest.TestCase):
    def test_preview_ignores_all_pixels_outside_roi(self):
        roi = ROIConfig(enabled=True, x1=20, y1=20, x2=80, y2=80)
        first = np.full((100, 100, 3), 50, dtype=np.uint8)
        second = np.full_like(first, 250)
        second[20:80, 20:80] = first[20:80, 20:80]
        np.testing.assert_array_equal(draw_roi(first, roi), draw_roi(second, roi))
        self.assertFalse(draw_roi(first, roi)[:18].any())
        np.testing.assert_array_equal(first, np.full_like(first, 50))

    def test_drag_each_corner_keeps_opposite_corner(self):
        roi = (100, 100, 500, 400)
        for corner, point, expected in [
            ('nw', (120, 130), (120, 130, 500, 400)),
            ('ne', (520, 130), (100, 130, 520, 400)),
            ('sw', (120, 430), (120, 100, 500, 430)),
            ('se', (520, 430), (100, 100, 520, 430)),
        ]:
            with self.subTest(corner=corner):
                self.assertEqual(roi_settings.drag_roi(roi, corner, point, (0, 0), (640, 480)), expected)

    def test_move_right_preserves_size_and_stops_at_frame_edge(self):
        self.assertEqual(
            roi_settings.drag_roi((100, 100, 500, 400), 'move', (600, 200), (200, 200), (640, 480)),
            (240, 100, 640, 400),
        )

    def test_corner_cannot_cross_opposite_corner_or_frame_bounds(self):
        self.assertEqual(
            roi_settings.drag_roi((100, 100, 500, 400), 'nw', (700, -50), (0, 0), (640, 480)),
            (480, 0, 500, 400),
        )

    def test_preview_letterbox_is_not_part_of_camera_coordinates(self):
        viewport = roi_settings.fit_viewport((1920, 1080), (1000, 700))
        self.assertEqual(viewport, (0, 69, 1000, 562))
        self.assertEqual(roi_settings.preview_to_frame((500, 350), (1920, 1080), viewport), (960, 540))
        self.assertIsNone(roi_settings.preview_to_frame((500, 20), (1920, 1080), viewport))

    def test_settings_survive_reload_and_remain_independent_by_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            roi_settings.save_roi(root, 1, (100, 100, 500, 400))
            roi_settings.save_roi(root, 2, (200, 150, 600, 450))
            self.assertEqual(roi_settings.load_roi(root, 1), (100, 100, 500, 400))
            self.assertEqual(roi_settings.load_roi(root, 2), (200, 150, 600, 450))
            self.assertIsNone(roi_settings.load_roi(root, 3))

    def test_bad_settings_do_not_replace_default_roi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            roi_settings.save_roi(root, 1, (100, 100, 500, 400))
            path = root / 'configs' / 'roi_linha_1.json'
            path.write_text(json.dumps({'x1': 500, 'y1': 100, 'x2': 10, 'y2': 400}))
            self.assertIsNone(roi_settings.load_roi(root, 1))
            path.write_text('invalid JSON')
            self.assertIsNone(roi_settings.load_roi(root, 1))


class RoiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.app = SettingsServiceMixin()
        self.app._require_admin = lambda: True
        self.app.cfg = SimpleNamespace(root_dir=self.root, instance=SimpleNamespace(line_number=1),
                                       roi=ROIConfig(True, 50, 50, 150, 150))
        self.app.inspector = SimpleNamespace(cfg=self.app.cfg)
        self.app.auto_mode = SimpleNamespace(get=lambda: False)
        self.frame = np.arange(480*640*3, dtype=np.uint8).reshape(480, 640, 3)
        self.app._get_latest_camera_frame = lambda: self.frame
        self.app._reset_auto_state = lambda: None
        self.app._set_status_text = lambda text: None

    def test_denied_roi_does_not_change_crop_or_disk(self):
        self.app._require_admin = lambda: False
        with self.assertRaises(RuntimeError):
            self.app._save_roi_from_editor((200, 100, 600, 400), (640, 480))
        self.assertIsNone(roi_settings.load_roi(self.root, 1))
        self.assertEqual(crop_roi(self.frame, self.app.cfg.roi).shape[:2], (100, 100))

    def test_save_changes_actual_crop_and_persists_coordinates(self):
        self.app._save_roi_from_editor((200, 100, 600, 400), (640, 480))
        actual = crop_roi(self.frame, self.app.inspector.cfg.roi)
        np.testing.assert_array_equal(actual, self.frame[100:400, 200:600])
        self.assertEqual(roi_settings.load_roi(self.root, 1), (200, 100, 600, 400))
        self.assertIsNone(roi_settings.load_roi(self.root, 2))

    def test_auto_or_pending_inspection_blocks_save(self):
        for state in ({'is_processing': True}, {'queued_track_ids': {1}}, {'inspection_queue': [1]}):
            with self.subTest(state=state), patch.dict(self.app.__dict__, state):
                with self.assertRaises(RuntimeError):
                    self.app._save_roi_from_editor((200, 100, 600, 400), (640, 480))
        self.app.auto_mode = SimpleNamespace(get=lambda: True)
        with self.assertRaises(RuntimeError):
            self.app._save_roi_from_editor((200, 100, 600, 400), (640, 480))
        self.assertIsNone(roi_settings.load_roi(self.root, 1))
        self.assertEqual(self.app.cfg.roi.x1, 50)

    def test_resolution_change_and_disk_failure_leave_active_roi_unchanged(self):
        with self.assertRaises(RuntimeError):
            self.app._save_roi_from_editor((200, 100, 600, 400), (1920, 1080))
        with patch.object(roi_settings, 'save_roi', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                self.app._save_roi_from_editor((200, 100, 600, 400), (640, 480))
        self.assertEqual(self.app.cfg.roi.x1, 50)

    def test_worker_still_finishing_after_emergency_blocks_roi_change(self):
        worker = queue.Queue()
        worker.put('in-flight inspection')
        worker.get_nowait()
        self.app.inspection_worker_queue = worker
        self.assertTrue(self.app._roi_inspection_busy())
        worker.task_done()
        self.assertFalse(self.app._roi_inspection_busy())

    def test_reopening_config_restores_each_lines_roi(self):
        config_dir = self.root / 'configs'
        config_dir.mkdir()
        original = Path(__file__).resolve().parents[1] / 'ai_module/configs/default.yaml'
        (config_dir / 'default.yaml').write_bytes(original.read_bytes())
        roi_settings.save_roi(self.root, 1, (100, 100, 500, 400))
        roi_settings.save_roi(self.root, 2, (200, 150, 600, 450))
        for line, expected in [(1, 100), (2, 200)]:
            with patch('vision.config.__file__', str(self.root / 'vision/config.py')):
                with patch.dict('os.environ', {'TUBOVISION_LINE_NUMBER': str(line)}):
                    cfg = load_config()
            self.assertEqual(cfg.roi.x1, expected)
            self.assertTrue(cfg.roi.enabled)

    def test_editing_blocks_manual_processing_and_automatic_enqueue(self):
        camera = CameraServiceMixin()
        camera.roi_editor_active = True
        self.assertFalse(camera._try_begin_processing(0))
        self.assertFalse(camera._enqueue_inspection_job(None, None, '2517', '1'))


class RoiDialogTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.saved = []
        self.closed = []
        self.dialog = ROIEditor(
            self.root, lambda: np.zeros((480, 640, 3), dtype=np.uint8),
            (100, 100, 500, 400), 'A',
            lambda rect, size: self.saved.append((rect, size)),
            lambda: self.closed.append(True),
        )
        self.dialog.withdraw()
        self.dialog.after_cancel(self.dialog.timer)
        self.dialog.render()
        self.addCleanup(lambda: self.dialog.close() if not self.dialog.closed else None)

    def test_dialog_renders_four_handles_and_cancel_discards_draft(self):
        self.assertEqual(len(self.dialog.canvas.find_withtag('roi')), 5)
        self.assertEqual(len(self.dialog.corners), 4)
        self.dialog.rect = (120, 100, 520, 400)
        self.dialog.close()
        self.assertEqual(self.saved, [])
        self.assertEqual(self.closed, [True])

    def test_save_delivers_draft_and_frame_dimensions(self):
        self.dialog.rect = (120, 100, 520, 400)
        self.dialog.save()
        self.assertEqual(self.saved, [((120, 100, 520, 400), (640, 480))])
        self.assertEqual(self.closed, [True])

    def test_reset_restores_original_rectangle_without_saving(self):
        self.dialog.rect = (120, 100, 520, 400)
        self.dialog.reset()
        self.assertEqual(self.dialog.rect, (100, 100, 500, 400))
        self.assertEqual(self.saved, [])


if __name__ == '__main__':
    unittest.main()
