import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
import cv2
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ai_module'))
from vision.manual_camera import hold_manual


class ManualCameraTests(unittest.TestCase):
    def test_windows_modes_preserve_position_and_exposure_without_zero_toggle(self):
        for backend in ('MSMF', 'DSHOW'):
            for prop, auto, value in ((cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS, 123),
                                      (cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_AUTO_EXPOSURE, -6)):
                with self.subTest(backend=backend, prop=prop):
                    state = {prop: value, auto: 1}
                    cap = Mock()
                    cap.getBackendName.return_value = backend
                    cap.get.side_effect = lambda p: state[p]
                    cap.set.side_effect = lambda p, v: state.update({p: v, auto: 0}) or True
                    self.assertTrue(hold_manual(cap, prop, auto)[0])
                    cap.set.assert_called_once_with(prop, value)

    def test_unavailable_exposure_is_not_replaced_with_arbitrary_value(self):
        cap = Mock()
        cap.get.return_value = 0
        self.assertFalse(hold_manual(cap, cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_AUTO_EXPOSURE)[0])
        cap.set.assert_not_called()

    def test_driver_rejection_is_reported(self):
        cap = Mock()
        cap.getBackendName.return_value = 'MSMF'
        cap.get.return_value = -6
        cap.set.return_value = False
        self.assertFalse(hold_manual(cap, cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_AUTO_EXPOSURE)[0])
